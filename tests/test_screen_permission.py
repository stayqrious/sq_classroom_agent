import plistlib
import subprocess
from pathlib import Path

import pytest

from sq_classroom import installer, screen_permission as permission
from sq_classroom.__main__ import main


@pytest.fixture
def setup(tmp_path, monkeypatch):
    exe = tmp_path / permission.APP_NAME / "Contents/MacOS/Classroom"
    exe.parent.mkdir(parents=True)
    exe.touch()
    monkeypatch.setattr(permission, "_console_uid", lambda: 501)
    monkeypatch.setattr(installer, "install_dir", lambda: tmp_path)
    monkeypatch.setattr(installer, "IS_COMPILED", True)
    monkeypatch.setattr(installer, "is_admin", lambda: True)
    monkeypatch.setattr(installer, "class_hours", lambda: "test hours")
    monkeypatch.setattr(installer, "current_exe", lambda: tmp_path / "setup")
    monkeypatch.setattr(installer.sys, "platform", "darwin")
    monkeypatch.setattr(installer, "_mac_install", lambda: pytest.fail("started without permission"))
    return tmp_path


@pytest.mark.parametrize("replies", [[b"denied"], [b""], [b"approved:on", b"denied"],
                                     [b"approved:on", b""], [b"approved:on\ndenied"], [b"granted"]])
def test_declining_or_missing_result_stops_setup(setup, monkeypatch, replies):
    monkeypatch.setattr(permission, "_launch", lambda *args: replies.pop(0))
    with pytest.raises(installer.InstallError, match="Screen Recording"):
        installer.install()
    assert not replies


def test_check_from_new_process_in_same_session(setup, monkeypatch):
    events = []

    def launch(app, uid, mode, *args):
        assert app == setup / permission.APP_NAME and uid == 501
        events.append(mode)
        return {"--request": b"approved:on", "--check": b"granted"}[mode]

    monkeypatch.setattr(permission, "_launch", launch)
    monkeypatch.setattr(installer, "_mac_install", lambda: events.append("installed"))
    installer.install()
    assert events == ["--request", "--check", "installed"]


def test_account_switch_cannot_complete_setup(setup, monkeypatch):
    uids = iter([501, 501, 502])
    monkeypatch.setattr(permission, "_console_uid", lambda: next(uids))
    monkeypatch.setattr(permission, "_launch", lambda app, uid, mode, *args: b"approved:on" if mode == "--request" else b"granted")
    with pytest.raises(installer.InstallError):
        installer.install()


def test_timeout_and_standalone_install_fail_closed(setup, monkeypatch):
    def timeout(*args):
        raise subprocess.TimeoutExpired("open", 300)
    monkeypatch.setattr(permission, "_launch", timeout)
    with pytest.raises(installer.InstallError, match="Could not check"):
        installer.install()
    (setup / permission.APP_NAME / "Contents/MacOS/Classroom").unlink()
    with pytest.raises(installer.InstallError, match=".pkg"):
        installer.install()


def test_update_of_existing_service_does_not_request(setup, monkeypatch):
    updates = setup / "updates"
    updates.mkdir()
    monkeypatch.setattr(installer, "current_exe", lambda: updates / "sq-classroom-2.0.0")
    monkeypatch.setattr(permission, "_launch", lambda *args: b"denied")
    (updates / "expect").touch()
    with pytest.raises(installer.InstallError):
        installer.install()
    installer.installed_exe().touch()
    monkeypatch.setattr(installer, "_mac_install", lambda: None)
    assert "installed" in installer.install()


def test_windows_screen_notice_is_mandatory_even_with_yes(setup, monkeypatch):
    calls = []
    monkeypatch.setattr(installer.sys, "platform", "win32")
    monkeypatch.setattr(installer, "_windows_install", lambda: calls.append("installed"))
    assert main(["install", "--yes"]) == 1
    assert not calls
    assert main(["install", "--acknowledge-screen-notice"]) == 0
    assert calls == ["installed"]


def test_windows_notice_declined_before_elevation_or_network(monkeypatch):
    shown = []
    monkeypatch.setattr(installer, "hide_console", lambda: None)
    monkeypatch.setattr(installer, "is_installed_copy", lambda: False)
    monkeypatch.setattr(installer, "confirm", lambda text: shown.append(text) or len(shown) == 1)
    monkeypatch.setattr(installer, "class_hours", lambda: pytest.fail("network"))
    monkeypatch.setattr(installer, "relaunch_elevated", lambda _: pytest.fail("elevation"))
    assert installer.windows_setup() == 1
    assert installer.SCREEN_NOTICE in shown[-1]


def test_mac_app_identity_and_no_capture_api():
    pkg = Path(__file__).resolve().parents[1] / "tools/macos_pkg"
    info = plistlib.loads((pkg / "Info.plist").read_bytes())
    assert info["CFBundleIdentifier"] == "com.stayqrious.classroom.screen"
    assert info["CFBundleExecutable"] == "Classroom"
    source = (pkg / "Permission.m").read_text()
    assert "CGRequestScreenCaptureAccess()" in source and "CGPreflightScreenCaptureAccess()" in source
    assert all(name not in source for name in ("CGWindowListCreateImage", "CGDisplayCreateImage", "SCStream", "NSURLSession"))
