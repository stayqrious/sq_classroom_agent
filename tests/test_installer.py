import plistlib
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from sq_classroom import installer
from sq_classroom.__main__ import main

TASK_NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def test_windows_task_runs_as_system_at_boot_and_restarts():
    xml = installer.windows_task_xml(Path(r"C:\Program Files\StayQrious & Co\sq-classroom.exe"))
    root = ET.fromstring(xml.replace('encoding="UTF-16"', ""))  # ElementTree wants str without encoding
    assert root.find("t:Principals/t:Principal/t:UserId", TASK_NS).text == "S-1-5-18"  # SYSTEM
    assert root.find("t:Triggers/t:BootTrigger", TASK_NS) is not None
    # Started again within a minute if killed: a repeating trigger, and only one copy at a time.
    assert root.find("t:Triggers/t:TimeTrigger/t:Repetition/t:Interval", TASK_NS).text == "PT1M"
    assert root.find("t:Triggers/t:TimeTrigger/t:Repetition/t:Duration", TASK_NS) is None  # forever
    assert root.find("t:Settings/t:MultipleInstancesPolicy", TASK_NS).text == "IgnoreNew"
    assert root.find("t:Settings/t:ExecutionTimeLimit", TASK_NS).text == "PT0S"
    assert root.find("t:Settings/t:RestartOnFailure/t:Count", TASK_NS).text == "999"
    exec_ = root.find("t:Actions/t:Exec", TASK_NS)
    assert exec_.find("t:Command", TASK_NS).text == r"C:\Program Files\StayQrious & Co\sq-classroom.exe"
    assert exec_.find("t:Arguments", TASK_NS).text == "run"


def test_mac_plist_keeps_the_agent_alive():
    plist = plistlib.loads(installer.mac_plist(Path("/Library/StayQrious/Classroom/sq-classroom")).encode())
    assert plist["ProgramArguments"] == ["/Library/StayQrious/Classroom/sq-classroom", "run"]
    assert plist["RunAtLoad"] is True and plist["KeepAlive"] is True


def test_linux_unit_restarts_always():
    unit = installer.linux_unit(Path("/opt/sq-classroom/sq-classroom"))
    assert "ExecStart=/opt/sq-classroom/sq-classroom run" in unit
    assert "Restart=always" in unit and "User=root" in unit
    assert "StartLimitIntervalSec=0" in unit  # never give up restarting


def test_install_refuses_outside_the_built_executable(monkeypatch):
    monkeypatch.setattr(installer, "IS_COMPILED", False)
    with pytest.raises(installer.InstallError, match="built executable"):
        installer.install()


def test_install_and_uninstall_need_admin(monkeypatch):
    monkeypatch.setattr(installer, "IS_COMPILED", True)
    monkeypatch.setattr(installer, "is_admin", lambda: False)
    for action in (installer.install, installer.uninstall):
        with pytest.raises(installer.InstallError, match="administrator"):
            action()


def test_cli_reports_install_errors(monkeypatch, capsys):
    monkeypatch.setattr(installer.sys, "platform", "linux")
    monkeypatch.setattr(installer, "IS_COMPILED", False)
    assert main(["install"]) == 1
    assert "built executable" in capsys.readouterr().err


def test_started_from_shell_looks_past_the_onefile_launcher(monkeypatch):
    class P:
        def __init__(self, name, parents=()):
            self._name, self._parents = name, list(parents)

        def name(self):
            return self._name

        def parents(self):
            return self._parents

    def using(chain):
        monkeypatch.setattr(installer.psutil, "Process", lambda: P("sq-classroom.exe", [P(n) for n in chain]))

    using(["sq-classroom.exe", "explorer.exe"])  # double-click, onefile launcher in between
    assert installer.started_from_shell() is False
    using(["sq-classroom.exe", "powershell.exe"])  # typed in PowerShell
    assert installer.started_from_shell() is True
    using(["cmd.exe"])
    assert installer.started_from_shell() is True


def test_class_hours_come_from_the_published_policy(monkeypatch):
    import json

    from sq_classroom import policy
    from sq_classroom.default_policy import DEFAULT_POLICY

    published = json.loads(json.dumps(DEFAULT_POLICY))
    published["schedule"]["windows"] = [{"days": [1, 2, 3], "start": "10:00", "end": "13:00"}]
    monkeypatch.setattr(policy, "http_fetcher", lambda url, timeout: lambda: (json.dumps(published).encode(), None))
    assert installer.class_hours() == "Mon-Wed 10:00-13:00 IST"

    def offline(url, timeout):
        def fetch():
            raise OSError("no network")
        return fetch

    monkeypatch.setattr(policy, "http_fetcher", offline)
    assert installer.class_hours() == "Mon-Fri 09:30-16:30 IST"  # the built-in default


def test_a_policy_url_given_at_install_is_passed_to_the_service(monkeypatch):
    assert installer.service_arguments() == ["run"]
    monkeypatch.setattr(installer.config, "POLICY_URL", "file:///C:/Program Data/ci policy.json")
    assert installer.service_arguments() == ["run", "--policy-url", "file:///C:/Program Data/ci policy.json"]
    assert '<Arguments>run --policy-url "file:///C:/Program Data/ci policy.json"</Arguments>' in installer.windows_task_xml(Path("C:/x.exe"))
    plist = plistlib.loads(installer.mac_plist(Path("/x")).encode())
    assert plist["ProgramArguments"] == ["/x", "run", "--policy-url", "file:///C:/Program Data/ci policy.json"]
    monkeypatch.setattr(installer.config, "POLICY_URL", "https://example.com/a%20b.json")
    assert "ExecStart=/x run --policy-url https://example.com/a%%20b.json" in installer.linux_unit(Path("/x"))


def test_update_source_given_at_install_is_passed_to_the_service(monkeypatch):
    monkeypatch.setattr(installer.config, "UPDATE_URL", "file:///tmp/latest.json")
    monkeypatch.setattr(installer.config, "UPDATE_PUBLIC_KEY_HEX", "ab" * 32)
    assert installer.service_arguments() == ["run", "--update-url", "file:///tmp/latest.json", "--update-key", "ab" * 32]
