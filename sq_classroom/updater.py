"""Automatic updates of the agent itself.

CI publishes each new version as a release of this repository (config.RELEASES_REPO, public),
with a signed manifest, ``latest.json``, next to the files:

    {"version": "0.1.1", "rollout_percent": 100,
     "files": {"windows": {"url": ..., "sha256": ..., "size": ...},
               "macos-arm64": {...}, "macos-x86_64": {...}}}

Outside class hours the agent checks it. When it names a newer version for this device, the
agent downloads the file for its OS and chip, checks its SHA-256 against the signed manifest,
and starts an update helper: a copy of the current agent, running on its own. The helper runs
the new file's ``install`` (the same in-place upgrade a person would run), then waits for the
new agent to report that it is working. If it doesn't, the helper reinstalls the version it
is a copy of and records the new one as failed, so it is never tried again.

Everything lives in ``<install folder>/updates``, which only administrators can change and
which reinstalling doesn't reset.
"""

import contextlib
import hashlib
import json
import logging
import os
import platform
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path

import psutil

from . import __version__, config, installer
from .policy import PolicyError, verify_signed

log = logging.getLogger(__name__)

SUFFIX = ".exe" if sys.platform == "win32" else ""
HELPER_NAME = f"sq-classroom-update-helper{SUFFIX}"
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024


def updates_dir() -> Path:
    return installer.install_dir() / "updates"


def parse_version(text: str) -> tuple[int, ...]:
    """A comparable key for "1.2.3" or a branch build's "1.2.3-dev.45", which sorts just before 1.2.3."""
    base, dev = str(text), None
    if "-dev." in base:
        base, dev = base.split("-dev.", 1)
    parts = [int(part) for part in base.split(".")]
    if not parts or any(part < 0 for part in parts) or (dev is not None and not dev.isdigit()):
        raise ValueError(f"bad version {text!r}")
    parts += [0] * (3 - len(parts))
    return (*parts, 0, int(dev)) if dev is not None else (*parts, 1, 0)


def platform_key() -> str:
    """Which file in the manifest this device needs."""
    if sys.platform == "win32":
        return "windows"
    machine = platform.machine().lower()
    chip = "arm64" if machine in ("arm64", "aarch64") else "x86_64"
    return f"{'macos' if sys.platform == 'darwin' else 'linux'}-{chip}"


def validate_manifest(manifest) -> dict:
    def require(ok, message):
        if not ok:
            raise PolicyError(f"bad update manifest: {message}")

    require(isinstance(manifest, dict), "not an object")
    try:
        parse_version(manifest.get("version"))
    except (TypeError, ValueError):
        require(False, "version must look like 1.2.3")
    percent = manifest.get("rollout_percent", 100)
    require(isinstance(percent, int) and 0 <= percent <= 100, "rollout_percent must be 0-100")
    files = manifest.get("files")
    require(isinstance(files, dict), "files must be an object")
    for key, entry in files.items():
        require(isinstance(entry, dict), f"files.{key} must be an object")
        require(isinstance(entry.get("url"), str) and entry["url"].startswith(("https://", "file://")),
                f"files.{key}.url must be https")
        sha = entry.get("sha256")
        require(isinstance(sha, str) and len(sha) == 64 and all(c in "0123456789abcdef" for c in sha),
                f"files.{key}.sha256 must be 64 hex digits")
    return manifest


def in_rollout(device_id: str, percent: int) -> bool:
    """A stable slice of devices: the same device is in or out of a 10% rollout every time."""
    bucket = int(hashlib.sha256(device_id.encode()).hexdigest()[:8], 16) % 100
    return bucket < percent


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, expected_sha256: str, target: Path, timeout: float = 60) -> Path:
    """Download ``url`` to ``target`` and keep it only if its SHA-256 matches."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    digest, size = hashlib.sha256(), 0
    request = urllib.request.Request(url, headers={"User-Agent": "sq-classroom-agent"})
    with urllib.request.urlopen(request, timeout=timeout) as response, partial.open("wb") as out:  # noqa: S310
        for block in iter(lambda: response.read(1024 * 1024), b""):
            size += len(block)
            if size > MAX_DOWNLOAD_BYTES:
                raise PolicyError("update download is too large")
            digest.update(block)
            out.write(block)
    if digest.hexdigest() != expected_sha256:
        partial.unlink(missing_ok=True)
        raise PolicyError("update download doesn't match the signed manifest")
    os.chmod(partial, 0o755)
    os.replace(partial, target)
    return target


class State:
    """``state.json``: the last version installed by an update, and versions that failed."""

    def __init__(self, path: Path):
        self.path = path
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = {}
        self.applied = str(data.get("applied", "0"))
        self.failed = [str(v) for v in data.get("failed", [])]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"applied": self.applied, "failed": self.failed}))
        os.replace(tmp, self.path)


def device_id(directory: Path) -> str:
    path = directory / "device_id"
    try:
        return path.read_text().strip()
    except OSError:
        value = uuid.uuid4().hex
        directory.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        return value


def fetch_json(url: str, timeout: float = 30):
    request = urllib.request.Request(url, headers={"User-Agent": "sq-classroom-agent", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        return json.loads(response.read())


class Updater:
    def __init__(
        self,
        url: str = "",
        public_key_hex: str = "",
        directory: Path | None = None,
        current_version: str = __version__,
        fetch: Callable[[str], object] = fetch_json,
        start: Callable[[list[str]], None] = installer.start_detached,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self.url = url or config.UPDATE_URL
        self.public_key_hex = public_key_hex if public_key_hex else config.UPDATE_PUBLIC_KEY_HEX
        self.directory = directory or updates_dir()
        self.current_version = current_version
        self.fetch = fetch
        self.start = start
        self.monotonic = monotonic
        self._last_check = float("-inf")
        self._started = monotonic()
        self._expected = self._read("expect")  # set by the helper before this agent was started
        self._reported_healthy = False

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.public_key_hex and installer.IS_COMPILED)

    def _read(self, name: str) -> dict:
        try:
            return json.loads((self.directory / name).read_text())
        except (OSError, ValueError):
            return {}

    def report_healthy_if_due(self) -> None:
        """Tell a waiting update helper that this (new) agent has been running fine for a while."""
        if self._reported_healthy or not self._expected.get("nonce"):
            return
        if self.monotonic() - self._started < config.UPDATE_HEALTHY_AFTER_SECONDS:
            return
        (self.directory / "healthy").write_text(json.dumps({"nonce": self._expected["nonce"], "version": __version__}))
        self._reported_healthy = True
        log.info("reported version %s as working to the update helper", __version__)

    def helper_running(self) -> bool:
        try:
            pid = int((self.directory / "helper.pid").read_text())
            return "update-helper" in psutil.Process(pid).cmdline()
        except (OSError, ValueError, psutil.Error):
            return False

    def check_if_due(self) -> str | None:
        if not self.enabled or self.monotonic() - self._last_check < config.UPDATE_CHECK_SECONDS:
            return None
        self._last_check = self.monotonic()
        return self.check()

    def check(self) -> str | None:
        """Look for a newer version; if there is one for this device, start installing it."""
        if self.helper_running():
            return None
        manifest = validate_manifest(verify_signed(self.fetch(self.url), self.public_key_hex))
        version = manifest["version"]
        state = State(self.directory / "state.json")
        if parse_version(version) <= max(parse_version(self.current_version), parse_version(state.applied)):
            return None
        if version in state.failed:
            return None
        entry = manifest["files"].get(platform_key())
        if entry is None:
            return None
        if not in_rollout(device_id(self.directory), manifest.get("rollout_percent", 100)):
            return None

        log.info("version %s is available; downloading it", version)
        new = download(entry["url"], entry["sha256"], self.directory / f"sq-classroom-{version}{SUFFIX}")
        helper = self.directory / HELPER_NAME
        shutil.copy2(installer.installed_exe(), helper)  # this version, to fall back to
        os.chmod(helper, 0o755)
        nonce = secrets.token_hex(8)
        (self.directory / "expect").write_text(json.dumps({"nonce": nonce, "version": version}))
        (self.directory / "healthy").unlink(missing_ok=True)
        self.start([str(helper), "update-helper", "--new", str(new), "--new-version", version,
                    "--nonce", nonce, *installer.service_arguments()[1:]])
        return f"started the update to {version}"


def status() -> dict:
    """For ``sq-classroom status``."""
    state = State(updates_dir() / "state.json")
    return {
        "enabled": bool(config.UPDATE_URL and config.UPDATE_PUBLIC_KEY_HEX and installer.IS_COMPILED),
        "source": config.UPDATE_URL,
        "last_installed_by_update": None if state.applied == "0" else state.applied,
        "failed": state.failed,
    }


def run_helper(new: Path, version: str, nonce: str, directory: Path | None = None,
               run: Callable[[list[str]], int] | None = None, sleep: Callable[[float], None] = time.sleep,
               monotonic: Callable[[], float] = time.monotonic) -> bool:
    """The update helper: install ``new``; if it doesn't come up working, reinstall this version."""
    directory = directory or updates_dir()
    def default_run(args: list[str]) -> int:
        try:
            return subprocess.run(args, capture_output=True, timeout=600).returncode
        except subprocess.TimeoutExpired:
            log.error("%s took too long", args[0])
            return 1

    run = run or default_run
    extra = installer.service_arguments()[1:]
    me = installer.current_exe()
    (directory / "helper.pid").write_text(str(os.getpid()))
    state = State(directory / "state.json")
    try:
        log.info("installing version %s", version)
        try:
            ok = run([str(new), "install", *extra]) == 0
            if not ok:
                log.error("the new version's install failed")
        except OSError as exc:
            log.error("could not run the new version: %s", exc)
            ok = False
        if ok:
            deadline = monotonic() + config.UPDATE_HEALTH_TIMEOUT_SECONDS
            ok = False
            while monotonic() < deadline:
                try:
                    if json.loads((directory / "healthy").read_text()).get("nonce") == nonce:
                        ok = True
                        break
                except (OSError, ValueError):
                    pass
                sleep(5)
        if ok:
            state.applied = version
            log.info("version %s is installed and working", version)
        else:
            state.failed.append(version)
            log.error("version %s didn't start working; reinstalling %s", version, __version__)
            run([str(me), "install", *extra])
        state.save()
        return ok
    finally:
        for path in (directory / "expect", directory / "healthy", directory / "helper.pid", Path(new)):
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
