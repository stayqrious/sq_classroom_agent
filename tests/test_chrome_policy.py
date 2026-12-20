import json
import plistlib

from sq_classroom import chrome_policy
from sq_classroom.chrome_policy import LinuxJsonBackend, MacManagedPrefsStore, OwnedKeysBackend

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


def test_leave_external_edits_at_class_end(tmp_path):
    store = FakeStore({"URLBlocklist": ["original"]})
    backend = OwnedKeysBackend(store, tmp_path / "owned.json")
    backend.apply(POLICIES)
    store.data["URLBlocklist"] = ["new-admin-policy"]
    backend.clear(POLICIES)
    assert store.data == {"URLBlocklist": ["new-admin-policy"]}


def test_partial_apply_recovers_before_image(tmp_path, monkeypatch):
    import pytest

    store = FakeStore({"URLBlocklist": ["school.example"]})
    state = tmp_path / "owned.json"
    with monkeypatch.context() as m:
        m.setattr(store, "flush", lambda: (_ for _ in ()).throw(OSError("interrupted")))
        with pytest.raises(OSError):
            OwnedKeysBackend(store, state).apply(POLICIES)
    OwnedKeysBackend(store, state).clear()
    assert store.data == {"URLBlocklist": ["school.example"]}


def test_migrate_name_only_state(tmp_path):
    state = tmp_path / "owned.json"
    state.write_text(json.dumps(list(POLICIES)))
    store = FakeStore(POLICIES)
    backend = OwnedKeysBackend(store, state)
    backend.apply(POLICIES)
    backend.clear()
    assert store.data == {}
