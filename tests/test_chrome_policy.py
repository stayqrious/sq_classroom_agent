import json
import plistlib
import uuid

import pytest

from sq_classroom import chrome_policy
from sq_classroom.chrome_policy import LinuxJsonBackend, MacManagedPrefsStore, OwnedKeysBackend, WindowsRegistryStore

POLICIES = {"URLBlocklist": ["*"], "URLAllowlist": ["stayqrious.com"], "BrowserGuestModeEnabled": False}


def test_linux_backend_writes_reapplies_and_clears(tmp_path):
    chrome, chromium = tmp_path / "chrome", tmp_path / "chromium"
    backend = LinuxJsonBackend(dirs=[chrome, chromium])

    assert backend.apply(POLICIES) is True
    for directory in (chrome, chromium):
        assert json.loads((directory / "sq_classroom.json").read_text()) == POLICIES
    assert backend.apply(POLICIES) is False  # unchanged: nothing rewritten

    (chrome / "sq_classroom.json").write_text(json.dumps({"URLBlocklist": []}))  # tampered
    assert backend.apply(POLICIES) is True
    assert json.loads((chrome / "sq_classroom.json").read_text()) == POLICIES

    assert backend.clear() is True
    assert not (chrome / "sq_classroom.json").exists()
    assert backend.clear() is False


def test_linux_backend_reports_conflicting_files(tmp_path):
    backend = LinuxJsonBackend(dirs=[tmp_path])
    (tmp_path / "other.json").write_text(json.dumps({"URLAllowlist": ["*"], "HomepageLocation": "x"}))
    backend.apply(POLICIES)
    assert backend.conflicts(POLICIES) == {str(tmp_path / "other.json"): ["URLAllowlist"]}


class FakeStore:
    def __init__(self, data=None):
        self.data = dict(data or {})
        self.flushes = 0

    def normalize(self, value):
        return value

    def get(self, name):
        return self.data.get(name)

    def set(self, name, value):
        self.data[name] = value

    def delete(self, name):
        self.data.pop(name, None)

    def flush(self):
        self.flushes += 1


def test_owned_keys_backend_leaves_other_policies_alone(tmp_path):
    store = FakeStore({"HomepageLocation": "https://example.com"})
    backend = OwnedKeysBackend(store, tmp_path / "owned.json")

    assert backend.apply(POLICIES) is True
    assert store.data == {"HomepageLocation": "https://example.com", **POLICIES}
    assert backend.apply(POLICIES) is False

    store.data["URLBlocklist"] = []  # changed on the device
    assert backend.apply(POLICIES) is True
    assert store.data["URLBlocklist"] == ["*"]

    assert backend.apply({"URLBlocklist": ["*"]}) is True  # names dropped from the policy are removed
    assert "URLAllowlist" not in store.data

    assert backend.clear() is True
    assert store.data == {"HomepageLocation": "https://example.com"}
    assert backend.clear() is False


def test_clear_finds_settings_the_state_file_lost(tmp_path):
    # The agent stopped mid-class and a reinstall reset its data folder: no record survives.
    store = FakeStore({**POLICIES, "HomepageLocation": "https://example.com", "BrowserGuestModeEnabled": False})
    backend = OwnedKeysBackend(store, tmp_path / "owned.json")
    assert backend.clear() is False  # without the policy it can't tell
    assert backend.clear(POLICIES) is True
    assert store.data == {"HomepageLocation": "https://example.com"}


def test_clear_leaves_someone_elses_matching_values(tmp_path):
    # Another allowlist means these settings are someone else's, even where values coincide.
    store = FakeStore({"URLAllowlist": ["example.com"], "URLBlocklist": ["*"], "BrowserGuestModeEnabled": False})
    backend = OwnedKeysBackend(store, tmp_path / "owned.json")
    assert backend.clear(POLICIES) is False
    assert store.data == {"URLAllowlist": ["example.com"], "URLBlocklist": ["*"], "BrowserGuestModeEnabled": False}


def test_mac_store_round_trip(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(chrome_policy.subprocess, "run", lambda *a, **k: calls.append(a))
    path = tmp_path / "Managed Preferences" / "com.google.Chrome.plist"
    path.parent.mkdir()
    path.write_bytes(plistlib.dumps({"HomepageLocation": "https://example.com"}))
    backend = OwnedKeysBackend(MacManagedPrefsStore(path), tmp_path / "owned.json")

    assert backend.apply(POLICIES) is True
    assert plistlib.loads(path.read_bytes()) == {"HomepageLocation": "https://example.com", **POLICIES}
    assert calls  # cfprefsd restarted so Chrome sees the change
    assert backend.apply(POLICIES) is False

    backend.clear()
    assert plistlib.loads(path.read_bytes()) == {"HomepageLocation": "https://example.com"}


def test_existing_settings_survive_restart_refresh_and_multiple_cleanups(tmp_path, monkeypatch):
    monkeypatch.setattr(chrome_policy.subprocess, "run", lambda *args, **kwargs: None)
    path = tmp_path / "managed.plist"
    original = {"URLBlocklist": ["example.org"], "BrowserGuestModeEnabled": True,
                "URLAllowlist": POLICIES["URLAllowlist"], "PrintingEnabled": False}
    path.write_bytes(plistlib.dumps(original))

    def backend():
        return OwnedKeysBackend(MacManagedPrefsStore(path), tmp_path / "owned.json")

    backend().apply(POLICIES)
    backend().apply({**POLICIES, "URLBlocklist": ["second.example"]})
    backend().apply({"URLAllowlist": ["new.example"]})
    assert plistlib.loads(path.read_bytes()) == {**original, "URLAllowlist": ["new.example"]}
    assert backend().clear(POLICIES)
    assert not backend().clear(POLICIES)
    assert plistlib.loads(path.read_bytes()) == original


@pytest.mark.parametrize("external_edit", [False, True])
def test_mac_two_interrupted_replacements_preserve_recovery(tmp_path, monkeypatch, external_edit):
    path = tmp_path / "managed.plist"
    state = tmp_path / "owned.json"
    original = {"URLBlocklist": ["parent.example"], "PrintingEnabled": False}
    path.write_bytes(plistlib.dumps(original))
    first = {"URLBlocklist": ["first.example"]}
    second = {"URLBlocklist": ["second.example"]}

    def backend():
        return OwnedKeysBackend(MacManagedPrefsStore(path), state)

    # Stop after the atomic replacement, before the journal records success.
    with monkeypatch.context() as m:
        m.setattr(chrome_policy.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(OSError("after")))
        with pytest.raises(OSError, match="after"):
            backend().apply(first)
    assert plistlib.loads(path.read_bytes()) == {**original, **first}
    if external_edit:
        path.write_bytes(plistlib.dumps({**original, "URLBlocklist": ["admin.example"]}))

    # Save the new intent, then stop before the second plist replacement.
    with monkeypatch.context() as m:
        m.setattr(MacManagedPrefsStore, "flush", lambda self: (_ for _ in ()).throw(OSError("before")))
        with pytest.raises(OSError, match="before"):
            backend().apply(second)

    monkeypatch.setattr(chrome_policy.subprocess, "run", lambda *a, **kw: None)
    backend().clear()
    expected = {**original, "URLBlocklist": ["admin.example"]} if external_edit else original
    assert plistlib.loads(path.read_bytes()) == expected
    assert not backend().clear()


def test_mac_failed_flush_retries_in_the_same_process(tmp_path, monkeypatch):
    path = tmp_path / "managed.plist"
    backend = OwnedKeysBackend(MacManagedPrefsStore(path), tmp_path / "owned.json")
    monkeypatch.setattr(chrome_policy.subprocess, "run", lambda *a, **kw: None)
    with monkeypatch.context() as m:
        m.setattr(chrome_policy.plistlib, "dump", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError, match="disk full"):
            backend.apply(POLICIES)
    assert backend.apply(POLICIES)
    assert plistlib.loads(path.read_bytes()) == POLICIES
    assert backend.clear()
    assert not path.exists()


def test_leave_external_edits_at_class_end(tmp_path):
    store = FakeStore({"URLBlocklist": ["original"]})
    backend = OwnedKeysBackend(store, tmp_path / "owned.json")
    backend.apply(POLICIES)
    store.data["URLBlocklist"] = ["new-admin-policy"]
    backend.clear(POLICIES)
    assert store.data == {"URLBlocklist": ["new-admin-policy"]}


def test_partial_apply_recovers_before_image(tmp_path, monkeypatch):
    store = FakeStore({"URLBlocklist": ["school.example"]})
    state = tmp_path / "owned.json"
    with monkeypatch.context() as m:
        m.setattr(store, "flush", lambda: (_ for _ in ()).throw(OSError("interrupted")))
        with pytest.raises(OSError):
            OwnedKeysBackend(store, state).apply(POLICIES)
    OwnedKeysBackend(store, state).clear()
    assert store.data == {"URLBlocklist": ["school.example"]}


class InterruptibleRegistry(FakeStore, WindowsRegistryStore):
    """Simulate losing power between registry operations, including on non-Windows CI."""

    interrupt_at = None

    def set(self, name, value):
        if self.interrupt_at is None:
            return super().set(name, value)
        count, self.interrupt_at = self.interrupt_at, None
        self.delete(name)
        if count >= 0:
            self.data[name] = value[:count]
        raise OSError("interrupted registry write")


@pytest.mark.parametrize("count", [-1, 0, 1, 2])  # deleted, empty, partial or complete
@pytest.mark.parametrize("original", [{}, {"URLAllowlist": ["parent.example"]}])
def test_registry_interrupted_apply_then_cleanup(tmp_path, count, original):
    store = InterruptibleRegistry(original)
    state = tmp_path / "owned.json"
    store.interrupt_at = count
    with pytest.raises(OSError, match="interrupted"):
        OwnedKeysBackend(store, state).apply({"URLAllowlist": ["one.example", "two.example"]})

    OwnedKeysBackend(store, state).clear()
    assert store.data == original
    assert not OwnedKeysBackend(store, state).clear()


@pytest.mark.parametrize("cleanup", ["clear", "drop"])
def test_registry_interrupted_restore_can_resume(tmp_path, cleanup):
    original = {"URLBlocklist": ["parent.example", "other.example"]}
    store = InterruptibleRegistry(original)
    state = tmp_path / "owned.json"
    OwnedKeysBackend(store, state).apply({"URLBlocklist": ["*"]})
    store.interrupt_at = 1
    with pytest.raises(OSError, match="interrupted"):
        backend = OwnedKeysBackend(store, state)
        if cleanup == "clear":
            backend.clear()
        else:
            backend.apply({})

    assert OwnedKeysBackend(store, state).clear()
    assert store.data == original


def test_registry_only_recovers_prefix_of_active_write(tmp_path):
    store = InterruptibleRegistry({"URLBlocklist": ["parent.example"]})
    state = tmp_path / "owned.json"
    rules = {"URLBlocklist": ["one", "two"], "URLAllowlist": ["three", "four"]}
    store.interrupt_at = 1
    with pytest.raises(OSError, match="interrupted"):
        OwnedKeysBackend(store, state).apply(rules)
    store.data["URLAllowlist"] = ["three"]  # admin edit to a key we never reached
    OwnedKeysBackend(store, state).clear()
    assert store.data == {"URLBlocklist": ["parent.example"], "URLAllowlist": ["three"]}

    OwnedKeysBackend(store, state).apply(rules)
    store.data["URLBlocklist"] = ["one"]  # admin shortened a fully committed list
    OwnedKeysBackend(store, state).clear()
    assert store.data == {"URLBlocklist": ["one"], "URLAllowlist": ["three"]}


def test_registry_external_edit_after_interruption_survives(tmp_path):
    store = InterruptibleRegistry({"URLBlocklist": ["parent.example"]})
    state = tmp_path / "owned.json"
    store.interrupt_at = 1
    with pytest.raises(OSError, match="interrupted"):
        OwnedKeysBackend(store, state).apply({"URLBlocklist": ["one", "two"]})
    store.data["URLBlocklist"] = ["two"]  # not a prefix of the interrupted write
    assert not OwnedKeysBackend(store, state).clear()
    assert store.data == {"URLBlocklist": ["two"]}


def test_registry_interruption_on_windows(tmp_path, monkeypatch):
    winreg = pytest.importorskip("winreg")
    # Use an isolated key in the test user's hive, even on an elevated runner.
    monkeypatch.setattr(winreg, "HKEY_LOCAL_MACHINE", winreg.HKEY_CURRENT_USER)
    store = WindowsRegistryStore(rf"Software\SQClassroomTest-{uuid.uuid4().hex}")
    state = tmp_path / "owned.json"
    name = "URLAllowlist"
    original = ["parent.example", "other.example"]
    store.set(name, original)
    try:
        write = winreg.SetValueEx

        def interrupt(key, entry, *args):
            if entry == "2":
                raise OSError("interrupted registry write")
            write(key, entry, *args)

        with monkeypatch.context() as m:
            m.setattr(winreg, "SetValueEx", interrupt)
            with pytest.raises(OSError, match="interrupted"):
                OwnedKeysBackend(store, state).apply({name: ["one.example", "two.example"]})

        assert store.get(name) == ["one.example"]
        assert OwnedKeysBackend(store, state).clear()
        assert store.get(name) == original
    finally:
        store.delete(name)
        winreg.DeleteKeyEx(winreg.HKEY_CURRENT_USER, store.path, store.view)


def test_migrate_name_only_state(tmp_path):
    state = tmp_path / "owned.json"
    state.write_text(json.dumps(list(POLICIES)))
    store = FakeStore(POLICIES)
    backend = OwnedKeysBackend(store, state)
    backend.apply(POLICIES)
    backend.clear()
    assert store.data == {}
