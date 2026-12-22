"""Writing Chrome policy into the machine's local (platform) policy store.

Platform machine policy has the highest precedence in Chrome, above Google Admin
console (cloud) policy, so these values win for every profile on the machine,
including a signed-in edu profile.

    Windows  HKLM\\SOFTWARE\\Policies\\Google\\Chrome            (registry)
    macOS    /Library/Managed Preferences/com.google.Chrome.plist
    Linux    /etc/opt/chrome/policies/managed/sq_classroom.json (and the Chromium equivalent)

The agent re-applies the policy on every tick during class, so a value changed on
the device is put back within seconds. It snapshots the original values before
writing so existing local settings can be restored when class ends.
Check the result on a device at chrome://policy.
"""

import json
import logging
import os
import plistlib
import subprocess
import sys
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)


class ChromePolicyBackend(Protocol):
    def apply(self, policies: dict) -> bool:
        """Make the machine's policy match ``policies``. Returns True if anything changed."""

    def clear(self, policies: dict | None = None) -> bool:
        """Remove everything this agent wrote. Returns True if anything changed.

        ``policies`` (the current policy) lets a backend also find settings it wrote but lost
        track of.
        """


# --- Linux: one JSON file per directory, owned entirely by the agent ----------------------------

LINUX_POLICY_DIRS = (Path("/etc/opt/chrome/policies/managed"), Path("/etc/chromium/policies/managed"))
LINUX_POLICY_FILE = "sq_classroom.json"


class LinuxJsonBackend:
    def __init__(self, dirs=LINUX_POLICY_DIRS, filename: str = LINUX_POLICY_FILE):
        self.dirs = [Path(d) for d in dirs]
        self.filename = filename

    def apply(self, policies: dict) -> bool:
        content = json.dumps(policies, indent=2, sort_keys=True)
        changed = False
        for directory in self.dirs:
            path = directory / self.filename
            try:
                if path.read_text() == content:
                    continue
            except FileNotFoundError:
                pass
            directory.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(content)
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
            changed = True
        return changed

    def clear(self, policies: dict | None = None) -> bool:
        changed = False
        for directory in self.dirs:
            try:
                (directory / self.filename).unlink()
                changed = True
            except FileNotFoundError:
                pass
        return changed

    def conflicts(self, names) -> dict[str, list[str]]:
        """Other policy files that set any of ``names`` (Chrome's behaviour is then undefined)."""
        found: dict[str, list[str]] = {}
        for directory in self.dirs:
            for path in sorted(directory.glob("*.json")):
                if path.name == self.filename:
                    continue
                try:
                    data = json.loads(path.read_text())
                except (OSError, ValueError):
                    continue
                overlap = sorted(set(names) & set(data if isinstance(data, dict) else {}))
                if overlap:
                    found[str(path)] = overlap
        return found


# --- Windows and macOS: a shared store, so track which names the agent owns ---------------------


class KeyValueStore(Protocol):
    def normalize(self, value): ...
    def get(self, name: str): ...
    def set(self, name: str, value) -> None: ...
    def delete(self, name: str) -> None: ...
    def flush(self) -> None: ...


class OwnedKeysBackend:
    """Write a recovery journal before changing the shared registry or plist."""

    def __init__(self, store: KeyValueStore, state_path: Path, journal: Path | None = None):
        self.store = store
        self._is_registry = isinstance(store, WindowsRegistryStore)
        self.state_path = Path(state_path)  # names only, also understood by previous builds
        self.journal = journal or self.state_path.with_suffix(".restore.json")

    @staticmethod
    def _save(path: Path, data) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, sort_keys=True))
        os.replace(tmp, path)

    def _records(self) -> dict | None:
        try:
            # A damaged journal must not be overwritten with already restricted values.
            records = json.loads(self.journal.read_text())
            if not isinstance(records, dict) or not all(
                name.isalnum() and isinstance(row, dict) and "original" in row and "written" in row
                for name, row in records.items()
            ):
                raise ValueError("Invalid Chrome restoration journal")
            return records
        except FileNotFoundError:
            pass
        try:
            names = json.loads(self.state_path.read_text())
        except FileNotFoundError:
            return None
        # Older versions saved only names. Their original values cannot be recovered.
        if not isinstance(names, list) or not all(isinstance(n, str) and n.isalnum() for n in names):
            raise ValueError("Invalid legacy Chrome policy state")
        return {n: {"original": None, "written": self.store.get(n)} for n in names}

    def _set(self, records: dict, name: str, current, value) -> None:
        if not self._is_registry:
            self.store.set(name, value)
            return
        # Only the key being replaced can be partially written. Checkpoint it before
        # deletion, including when putting back the original after an interruption.
        row = records[name]
        row.update(written=current, pending=value)
        self._save(self.journal, records)
        self.store.set(name, value)
        row["written"] = row.pop("pending")

    def _matches_write(self, row: dict, current) -> bool:
        if current == row["written"]:
            return True
        if "pending" not in row:
            return False
        target = row["pending"]
        if current == target:
            return True
        # Windows deletes the key, then creates an empty list and fills it in order.
        # The Mac plist is replaced atomically, so a prefix there is an external edit.
        return self._is_registry and (
            current is None
            or (isinstance(current, list) and isinstance(target, list) and current == target[:len(current)])
        )

    def _restore(self, records: dict, names) -> bool:
        changed = False
        for name in names:
            row = records[name]
            current = self.store.get(name)
            original = row["original"]
            if current == original or not self._matches_write(row, current):
                continue  # already restored, or changed by another administrator
            if original is None:
                self.store.delete(name)
            else:
                self._set(records, name, current, original)
            changed = True
        return changed

    def apply(self, policies: dict) -> bool:
        records = self._records() or {}
        wanted = {name: self.store.normalize(value) for name, value in policies.items()}
        dropped = records.keys() - wanted.keys()
        writes = {}
        for name, value in wanted.items():
            current = self.store.get(name)
            row = records.setdefault(name, {"original": current, "written": current})
            if current != value:
                writes[name] = (current, value)
                if not self._is_registry:  # buffered until the single plist flush
                    # The previous plist replacement may have succeeded without
                    # its journal commit. Keep that value until this flush commits.
                    if "pending" in row and current == row["pending"]:
                        row["written"] = current
                    row["pending"] = value
        final = {n: {"original": records[n]["original"], "written": v} for n, v in wanted.items()}
        if not writes and not dropped and records == final and self.journal.exists():
            return False
        self._save(self.journal, records)
        changed = self._restore(records, dropped)
        for name, (current, value) in writes.items():
            self._set(records, name, current, value)
        if changed or writes:
            self.store.flush()
        self._save(self.journal, final)
        self._save(self.state_path, sorted(final))
        return changed or bool(writes)

    def clear(self, policies: dict | None = None) -> bool:
        records = self._records()
        if records is None:
            # Legacy recovery only. A completed restoration leaves an empty journal so
            # later idle ticks cannot mistake the parent's matching allowlist for ours.
            names = self._left_behind(policies or {})
            records = {n: {"original": None, "written": self.store.get(n)} for n in names}
        if not records:
            return False
        changed = self._restore(records, records)
        if changed:
            self.store.flush()
        self._save(self.journal, {})
        self._save(self.state_path, [])
        return changed

    def _left_behind(self, policies: dict) -> set[str]:
        """Settings from ``policies`` that are in the store although the state file lost them.

        This happens when the agent stopped during class (so it never cleared) and a reinstall
        then reset its data folder. The website allowlist is the signature: if the store holds
        exactly this policy's URLAllowlist, the agent wrote it, and so every setting that holds
        exactly this policy's value is the agent's too. Anyone else's settings differ.
        """
        if "URLAllowlist" not in policies:
            return set()
        if self.store.get("URLAllowlist") != self.store.normalize(policies["URLAllowlist"]):
            return set()
        return {name for name, value in policies.items() if self.store.get(name) == self.store.normalize(value)}


class WindowsRegistryStore:
    """HKLM\\SOFTWARE\\Policies\\Google\\Chrome. Lists are subkeys with values "1", "2", ..."""

    def __init__(self, path: str = r"SOFTWARE\Policies\Google\Chrome"):
        import winreg  # noqa: PLC0415 (Windows only)

        self.w = winreg
        self.path = path
        self.view = winreg.KEY_WOW64_64KEY  # Chrome reads the 64-bit view

    def normalize(self, value):
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, dict):
            return json.dumps(value, sort_keys=True)
        if isinstance(value, list):
            return [item if isinstance(item, str) else json.dumps(item) for item in value]
        return value

    def _key(self, sub: str = "", write: bool = False):
        access = self.w.KEY_READ | self.view | (self.w.KEY_WRITE if write else 0)
        full = f"{self.path}\\{sub}" if sub else self.path
        if write:
            return self.w.CreateKeyEx(self.w.HKEY_LOCAL_MACHINE, full, 0, access)
        return self.w.OpenKeyEx(self.w.HKEY_LOCAL_MACHINE, full, 0, access)

    def get(self, name: str):
        try:
            with self._key(name) as sub:
                # Do not mistake a failed read halfway through for a partial write.
                items = []
                _, count, _ = self.w.QueryInfoKey(sub)
                for index in range(count):
                    value_name, value, _ = self.w.EnumValue(sub, index)
                    if value_name.isdigit():
                        items.append((int(value_name), value))
                return [value for _, value in sorted(items)]
        except FileNotFoundError:
            pass
        try:
            with self._key() as key:
                return self.w.QueryValueEx(key, name)[0]
        except FileNotFoundError:
            return None

    def set(self, name: str, value) -> None:
        self.delete(name)
        if isinstance(value, list):
            with self._key(name, write=True) as sub:
                for index, item in enumerate(value, start=1):
                    self.w.SetValueEx(sub, str(index), 0, self.w.REG_SZ, item)
            return
        with self._key(write=True) as key:
            if isinstance(value, int):
                self.w.SetValueEx(key, name, 0, self.w.REG_DWORD, value)
            else:
                self.w.SetValueEx(key, name, 0, self.w.REG_SZ, value)

    def delete(self, name: str) -> None:
        try:
            with self._key(write=True) as key:
                try:
                    self.w.DeleteKeyEx(key, name, self.view, 0)
                except FileNotFoundError:
                    pass
                try:
                    self.w.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
        except FileNotFoundError:
            pass

    def flush(self) -> None:
        pass  # Chrome watches the registry and reloads by itself


class MacManagedPrefsStore:
    """/Library/Managed Preferences/com.google.Chrome.plist, read by Chrome as mandatory policy."""

    def __init__(self, path: Path = Path("/Library/Managed Preferences/com.google.Chrome.plist")):
        self.path = Path(path)
        self._data: dict = {}
        self._dirty = False

    def _load(self) -> dict:
        if not self._dirty:  # re-read on every check, so on-device edits are noticed
            try:
                with self.path.open("rb") as handle:
                    self._data = plistlib.load(handle)
            except FileNotFoundError:
                self._data = {}
        return self._data

    def normalize(self, value):
        return value

    def get(self, name: str):
        return self._load().get(name)

    def set(self, name: str, value) -> None:
        self._load()[name] = value
        self._dirty = True

    def delete(self, name: str) -> None:
        self._load().pop(name, None)
        self._dirty = True

    def flush(self) -> None:
        data = self._load()
        # On failure the next tick must re-read the actual plist, not this buffer.
        self._dirty = False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if data:
            tmp = self.path.with_suffix(".tmp")
            with tmp.open("wb") as handle:
                plistlib.dump(data, handle)
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.path)
        else:
            self.path.unlink(missing_ok=True)
        # cfprefsd caches preferences; restarting it makes Chrome see the new file.
        subprocess.run(["/usr/bin/killall", "cfprefsd"], check=False, capture_output=True)


def backend_for_platform(data_dir: Path) -> ChromePolicyBackend:
    state = Path(data_dir) / "chrome_policy_owned.json"
    if sys.platform == "win32":
        # ProgramData may be pre-created by a user before installation. Never
        # restore registry values from there. Keep them alongside the admin-owned app.
        from .installer import install_dir
        return OwnedKeysBackend(WindowsRegistryStore(), state, install_dir() / "chrome.restore.json")
    if sys.platform == "darwin":
        return OwnedKeysBackend(MacManagedPrefsStore(), state)
    return LinuxJsonBackend()
