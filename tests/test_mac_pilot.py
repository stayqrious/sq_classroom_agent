import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from sq_classroom import mac_desktop, processes
from sq_classroom.policy import PolicyError, validate


def pilot():
    return json.loads(subprocess.check_output([sys.executable, "tools/mac_pilot.py"]))


def test_only_pilot_changes():
    production = json.loads(Path("site/policy.json").read_text())
    trial = validate(pilot())
    assert production["processes"]["macos"]["mode"] == "blocklist"
    assert trial["processes"]["windows"]["mode"] == "allowlist"
    production["processes"]["macos"] = trial["processes"]["macos"]
    assert production == trial


def test_reject_unsafe_scope():
    policy = pilot()
    rules = policy["processes"]["macos"]
    for bad in (rules, {"windows": rules}, {"macos": {**rules, "allow": []}},
                {"macos": {**rules, "block": ["Finder"]}}):
        with pytest.raises(PolicyError):
            validate({**policy, "processes": bad})


def test_only_console_desktop_apps(monkeypatch):
    policy = pilot()
    monkeypatch.setattr(processes.sys, "platform", "darwin")
    apps = {1: ("com.google.chrome", "/Chrome"), 2: ("com.example.game", "/Game"),
            3: ("com.apple.finder", "/System/Finder"),
            5: ("com.apple.voiceover", "/System/VoiceOver"),
            6: ("com.apple.printcenter", "/System/Print Center"),
            7: ("com.apple.safari", "/System/Safari"), 8: ("com.apple.finder", "/Finder")}
    monkeypatch.setattr(mac_desktop, "snapshot", lambda: (501, apps))
    rules = processes.for_platform(policy["processes"])

    def matches(pid, name, uid=501, prefix="/"):
        proc = SimpleNamespace(info={"name": name, "pid": pid, "exe": prefix + name},
                               uids=lambda: SimpleNamespace(real=uid))
        return processes._matches(proc, rules)

    assert matches(2, "Game")
    assert not matches(1, "Chrome")
    assert not matches(3, "Finder", prefix="/System/")
    assert not matches(5, "VoiceOver", prefix="/System/")
    assert not matches(6, "Print Center", prefix="/System/")
    assert matches(7, "Safari", prefix="/System/")
    assert matches(8, "Finder")
    assert not matches(4, "Background")
    assert not matches(2, "Other")
    assert not matches(2, "Game", 502)
    assert "desktop" not in policy["processes"]["macos"]


def test_unavailable_inventory_never_selects_everything(monkeypatch):
    def unavailable(*args):
        raise OSError("no desktop")
    monkeypatch.setattr(mac_desktop, "os", SimpleNamespace(stat=unavailable))
    assert mac_desktop.snapshot() == (None, {})
