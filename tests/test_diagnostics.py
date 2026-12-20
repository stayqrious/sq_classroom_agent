import json
import logging
import sys

import pytest
from sentry_sdk.transport import Transport

from sq_classroom import diagnostics, installer, screen_permission
from sq_classroom.__main__ import main
from tools.embed_sentry import embed


@pytest.fixture
def reporter(tmp_path, monkeypatch):
    envelopes = []

    class Memory(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    monkeypatch.setattr(diagnostics, "SENTRY_DSN", "https://public@ingest.invalid/123")
    make_client = diagnostics._client

    def create():
        client = make_client()
        client.transport = Memory()
        return client

    monkeypatch.setattr(diagnostics, "_client", create)
    handler = diagnostics.Reports(tmp_path)
    yield handler, envelopes
    handler.close()


def record(msg="could not fetch policy: %s", level=logging.WARNING):
    return logging.LogRecord("sq_classroom.policy", level, "/Users/student/private", 101,
                             msg, ("email@example.org?token=secret",), sys.exc_info())


def test_reporting_sends_only_approved_fields_and_deduplicates(tmp_path, reporter, monkeypatch):
    handler, envelopes = reporter
    diagnostics.save(tmp_path, "on")
    now = 2000
    monkeypatch.setattr(diagnostics.time, "monotonic", lambda: now)
    try:
        raise ValueError("private text with secret user ID")
    except ValueError:
        handler.emit(record())
        handler.emit(record())
    assert len(envelopes) == 1
    envelope, = envelopes
    item, = envelope.items
    event = item.get_event()
    assert set(event) == {"message", "level", "release", "platform", "fingerprint", "event_id", "timestamp", "tags"}
    assert event["tags"] == {"os": sys.platform, "component": "policy", "line": "101"}
    assert event["message"] == "Policy download or validation failed"
    assert all(secret not in envelope.serialize() for secret in (b"secret", b"student", b"private", b"example.org"))
    now += 3600
    handler.emit(record())
    assert len(envelopes) == 2


def test_no_client_for_opt_out_missing_or_corrupt_choice_and_no_dsn(tmp_path, reporter, monkeypatch):
    handler, envelopes = reporter
    handler.emit(record())
    diagnostics.save(tmp_path, "off")
    handler.emit(record())
    (tmp_path / diagnostics.SETTING).write_text("invalid")
    handler.emit(record())
    diagnostics.save(tmp_path, "on")
    monkeypatch.setattr(diagnostics, "SENTRY_DSN", "")
    handler.emit(record())
    assert handler.client is None
    assert not envelopes


def test_choice_rechecked_for_every_event_no_activity_or_raw_logs(tmp_path, reporter):
    handler, envelopes = reporter
    diagnostics.save(tmp_path, "on")
    handler.emit(record("closed: %s", logging.INFO))
    assert not envelopes
    handler.emit(record("private student details", logging.ERROR))
    diagnostics.save(tmp_path, "off")
    handler.emit(record())
    assert len(envelopes) == 1
    assert envelopes[0].items[0].get_event()["message"] == "Classroom error"
    assert b"student" not in envelopes[0].serialize()


def test_reporting_failure_does_not_stop_operation(tmp_path, reporter, monkeypatch):
    diagnostics.save(tmp_path, "on")
    handler, envelopes = reporter

    def unavailable():
        raise RuntimeError("Sentry unavailable")

    monkeypatch.setattr(diagnostics, "_client", unavailable)
    handler.emit(record())
    assert not envelopes


@pytest.mark.parametrize("value", ["http://public@ingest.invalid/42", "secret",
                                   "https://public:secret@ingest.invalid/42", "https://public@host/42?key=private"])
def test_build_rejects_non_public_or_insecure_dsn(tmp_path, value):
    with pytest.raises(ValueError):
        embed(value, tmp_path / "dsn.py")
    assert not (tmp_path / "dsn.py").exists()


def test_build_embeds_public_dsn_only(tmp_path):
    value = "https://public@o123.ingest.us.sentry.io/42"
    embed(value, tmp_path / "dsn.py")
    assert (tmp_path / "dsn.py").read_text().strip() == f"SENTRY_DSN = {value!r}"
    embed("", tmp_path / "dsn.py")
    assert (tmp_path / "dsn.py").read_text().strip() == "SENTRY_DSN = ''"


@pytest.fixture
def device(tmp_path, monkeypatch):
    monkeypatch.setattr(installer, "install_dir", lambda: tmp_path)
    monkeypatch.setattr(installer, "current_exe", lambda: tmp_path / "setup")
    monkeypatch.setattr(installer, "IS_COMPILED", True)
    monkeypatch.setattr(installer, "is_admin", lambda: True)
    monkeypatch.setattr(installer, "class_hours", lambda: "test")
    monkeypatch.setattr(installer, "_windows_install", lambda: None)
    monkeypatch.setattr(installer, "_mac_install", lambda: None)
    return tmp_path


@pytest.mark.parametrize("answer, expected", [(6, "on"), (7, "off"), (2, None)])
def test_windows_default_and_choice_survive_elevation(device, monkeypatch, answer, expected):
    prompts, elevated = [], []
    monkeypatch.setattr(installer, "hide_console", lambda: None)
    monkeypatch.setattr(installer, "is_installed_copy", lambda: False)
    monkeypatch.setattr(installer, "confirm", lambda _: True)
    monkeypatch.setattr(installer, "is_admin", lambda: False)
    monkeypatch.setattr(installer, "message_box", lambda text, flags: prompts.append((text, flags)) or answer)
    monkeypatch.setattr(installer, "relaunch_elevated", lambda args: elevated.append(args) or True)
    assert installer.windows_setup() == (1 if expected is None else 0)
    assert "Sentry" in prompts[0][0] and not prompts[0][1] & 0x100
    if expected is None:
        assert not elevated
    else:
        assert elevated == [f"install --gui --acknowledge-screen-notice --diagnostics {expected}"]


@pytest.mark.parametrize("saved, initial, selected", [(None, "on", "off"), ("off", "off", "on")])
def test_mac_choice_is_separate_from_screen_access(device, monkeypatch, saved, initial, selected):
    if saved:
        diagnostics.save(device, saved)
    monkeypatch.setattr(installer.sys, "platform", "darwin")

    def authorize(directory, default):
        assert default == initial
        return selected

    monkeypatch.setattr(screen_permission, "require_mac_permission", authorize)
    assert "installed" in installer.install()
    assert diagnostics.choice(device) == selected


def test_update_and_reinstallation_preserve_choice(device, monkeypatch):
    monkeypatch.setattr(installer.sys, "platform", "win32")
    installer.install(screen_notice=True)
    assert diagnostics.choice(device) == "on"
    diagnostics.save(device, "off")
    installer.install(screen_notice=True)
    assert diagnostics.choice(device) == "off"
    monkeypatch.setattr(installer, "_updating", lambda: True)
    installer.install(reports="on")
    assert diagnostics.choice(device) == "off"
    (device / diagnostics.SETTING).unlink()
    installer.install()
    assert not (device / diagnostics.SETTING).exists()


def test_change_preference_requires_installed_device_and_admin(device, monkeypatch, capsys):
    assert main(["configure", "--diagnostics", "on"]) == 1
    installer.installed_exe().touch()
    assert main(["configure", "--diagnostics", "on"]) == 0
    assert json.loads(capsys.readouterr().out)["preference"] == "on"
    monkeypatch.setattr(installer, "is_admin", lambda: False)
    assert main(["configure", "--diagnostics", "off"]) == 1
    assert diagnostics.choice(device) == "on"


def test_diagnostic_selection_does_not_change_service_or_policy_requests(device, monkeypatch):
    monkeypatch.setattr(installer.sys, "platform", "win32")
    arguments = installer.service_arguments()
    for value in ("off", "on"):
        installer.install(screen_notice=True, reports=value)
        assert installer.service_arguments() == arguments
        assert diagnostics.choice(device) == value


def test_macos_approval_can_skip_reports(device, monkeypatch):
    binary = device / screen_permission.APP_NAME / "Contents/MacOS/Classroom"
    binary.parent.mkdir(parents=True)
    binary.touch()
    monkeypatch.setattr(installer.sys, "platform", "darwin")
    monkeypatch.setattr(screen_permission, "_console_uid", lambda: 501)

    def launch(app, uid, mode, *args):
        if mode == "--request":
            assert args == ("--diagnostics-on",)
            return b"approved:off"
        assert mode == "--check"
        return b"granted"

    monkeypatch.setattr(screen_permission, "_launch", launch)
    assert "installed" in installer.install()
    assert (device / diagnostics.SETTING).read_bytes() == b"off"


@pytest.mark.parametrize("preference, count", [("on", 1), ("off", 0)])
def test_install_error_only_after_choice(device, monkeypatch, reporter, preference, count):
    monkeypatch.setattr(installer.sys, "platform", "win32")

    def fail():
        raise installer.InstallError("secret private details")

    monkeypatch.setattr(installer, "_windows_install", fail)
    with pytest.raises(installer.InstallError):
        installer.install(screen_notice=True, reports=preference)
    _, envelopes = reporter
    assert len(envelopes) == count
    if count:
        assert b"secret" not in envelopes[0].serialize()
        assert envelopes[0].items[0].get_event()["message"] == "Agent installation failed"
