import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from sq_classroom import config
from sq_classroom.agent import Agent
from sq_classroom.default_policy import DEFAULT_POLICY
from sq_classroom.trusted_time import Clock
from sq_classroom.processes import should_close


def test_blocklist_mode():
    cfg = {"mode": "blocklist", "allow": [], "block": ["Discord.exe", "firefox"]}
    assert should_close("discord.exe", cfg)
    assert should_close("Firefox", cfg)
    assert not should_close("notepad.exe", cfg)


def test_allowlist_mode_keeps_essentials_and_block_wins():
    cfg = {"mode": "allowlist", "allow": ["notepad.exe", "steam.exe"], "block": ["steam.exe"]}
    assert not should_close("notepad.exe", cfg)
    assert not should_close("explorer.exe", cfg)
    assert should_close("chrome.exe", cfg)  # Chrome runs only if it is in "allow"
    assert should_close("game.exe", cfg)
    assert should_close("steam.exe", cfg)


class FakeChrome:
    def __init__(self):
        self.applied = None
        self.cleared = 0

    def apply(self, policies):
        changed = self.applied != policies
        self.applied = policies
        return changed

    def clear(self, policies=None):
        self.cleared += 1
        had = self.applied is not None
        self.applied = None
        return had


class FakeStore:
    def __init__(self):
        self.loads = 0

    def load(self):
        self.loads += 1
        return DEFAULT_POLICY, "default"


def make_agent(local_time):
    moment = local_time.replace(tzinfo=ZoneInfo("Asia/Kolkata")).timestamp()
    chrome, store, enforced = FakeChrome(), FakeStore(), []
    clock = Clock.fixed(dt.datetime.fromtimestamp(moment, dt.timezone.utc))
    agent = Agent(store, chrome, clock, enforce_processes=lambda cfg: enforced.append(cfg) or [], monotonic=lambda: 0)
    return agent, chrome, store, enforced


def test_tick_during_class_applies_and_enforces():
    agent, chrome, _, enforced = make_agent(dt.datetime(2026, 11, 12, 10, 0))
    assert agent.tick() == config.ACTIVE_TICK_SECONDS
    assert chrome.applied == DEFAULT_POLICY["chrome"]
    assert enforced == [DEFAULT_POLICY["processes"]]


def test_tick_outside_class_clears_and_sleeps_until_class():
    agent, chrome, _, enforced = make_agent(dt.datetime(2026, 11, 12, 9, 29, 50))
    chrome.applied = {"stale": True}
    assert agent.tick() == 10  # wakes exactly at 09:30
    assert chrome.applied is None and enforced == []

    agent, *_ = make_agent(dt.datetime(2026, 11, 14, 10, 0))  # Saturday
    assert agent.tick() == config.IDLE_TICK_MAX_SECONDS


def test_policy_is_refreshed_only_when_due():
    agent, _, store, _ = make_agent(dt.datetime(2026, 11, 12, 10, 0))
    agent.tick()
    agent.tick()
    assert store.loads == 1


def test_unknown_time_applies_class_rules_and_keeps_asking_the_server():
    chrome, store, enforced = FakeChrome(), FakeStore(), []
    clock = Clock(counter=lambda: 0.0, boot=lambda: "")  # rebooted with no internet
    now = [0.0]
    agent = Agent(store, chrome, clock, enforce_processes=lambda cfg: enforced.append(cfg) or [], monotonic=lambda: now[0])
    assert agent.tick() == config.ACTIVE_TICK_SECONDS
    assert chrome.applied == DEFAULT_POLICY["chrome"] and enforced
    now[0] = config.UNKNOWN_TIME_REFRESH_SECONDS
    agent.tick()
    assert store.loads == 2  # retried after 30 s, not the usual minute


class FakeUpdater:
    def __init__(self):
        self.checks = self.health_reports = 0

    def check_if_due(self):
        self.checks += 1
        return None

    def report_healthy_if_due(self):
        self.health_reports += 1


def test_updates_are_checked_only_outside_class_hours():
    for local_time, expected_checks in ((dt.datetime(2026, 11, 12, 10, 0), 0), (dt.datetime(2026, 11, 12, 18, 0), 1)):
        agent, *_ = make_agent(local_time)
        agent.updater = FakeUpdater()
        agent.tick()
        assert agent.updater.checks == expected_checks
        assert agent.updater.health_reports == 1  # a new version reports it works, in class or not


def test_a_failing_update_check_never_stops_the_agent():
    agent, *_ = make_agent(dt.datetime(2026, 11, 12, 18, 0))

    class Broken(FakeUpdater):
        def check_if_due(self):
            raise OSError("no network")

    agent.updater = Broken()
    agent.tick()  # no exception


class FakeProc:
    def __init__(self, uid=None, username=None):
        self._uid = uid
        self.info = {"username": username}

    def uids(self):
        return type("uids", (), {"real": self._uid})()


def test_only_human_accounts_are_touched(monkeypatch):
    from sq_classroom import processes

    monkeypatch.setattr(processes.sys, "platform", "linux")
    assert processes.is_human_process(FakeProc(uid=1000))
    assert not processes.is_human_process(FakeProc(uid=0))  # root
    assert not processes.is_human_process(FakeProc(uid=999))  # system service accounts
    assert not processes.is_human_process(FakeProc(uid=65534))  # nobody

    monkeypatch.setattr(processes.sys, "platform", "win32")
    assert processes.is_human_process(FakeProc(username="LAPTOP\\student"))
    assert not processes.is_human_process(FakeProc(username="NT AUTHORITY\\SYSTEM"))
    assert not processes.is_human_process(FakeProc(username=None))


def test_windows_default_allows_only_chrome_and_windows(monkeypatch):
    from sq_classroom import processes

    monkeypatch.setattr(processes.sys, "platform", "win32")
    rules = processes.for_platform(DEFAULT_POLICY["processes"])
    assert rules["mode"] == "allowlist"
    for name in ("chrome.exe", "Chrome.exe", "explorer.exe", "svchost.exe", "sq-classroom.exe",
                 "StayQrious-Classroom-Setup.exe", "DefenderSessionHelper.exe"):
        assert not should_close(name, rules), name
    for name in ("notepad.exe", "msedge.exe", "discord.exe", "minecraft.exe", "taskmgr.exe"):
        assert should_close(name, rules), name


def test_macos_and_linux_keep_closing_only_listed_apps(monkeypatch):
    from sq_classroom import processes

    for platform, other_browser in (("darwin", "Safari"), ("linux", "firefox")):
        monkeypatch.setattr(processes.sys, "platform", platform)
        rules = processes.for_platform(DEFAULT_POLICY["processes"])
        assert rules["mode"] == "blocklist"
        assert should_close(other_browser, rules)
        assert not should_close("cfprefsd", rules)  # a background program the student runs


def test_shared_rules_and_missing_sections(monkeypatch):
    from sq_classroom import processes

    shared = {"mode": "blocklist", "block": ["steam"]}
    assert processes.for_platform(shared) is shared
    monkeypatch.setattr(processes.sys, "platform", "linux")
    assert not should_close("anything", processes.for_platform({"windows": {"mode": "allowlist"}}))


def test_would_close_lists_without_killing(monkeypatch):
    from sq_classroom import processes

    class Proc:
        def __init__(self, pid, name):
            self.info = {"pid": pid, "name": name, "username": "LAPTOP\\student"}

        def kill(self):
            raise AssertionError("must not kill")

    monkeypatch.setattr(processes.sys, "platform", "win32")
    monkeypatch.setattr(processes.psutil, "process_iter", lambda attrs: [Proc(10, "notepad.exe"), Proc(11, "chrome.exe"), Proc(12, "notepad.exe")])
    assert processes.would_close(DEFAULT_POLICY["processes"]) == ["notepad.exe"]


@pytest.fixture
def windows(monkeypatch):
    from sq_classroom import processes

    monkeypatch.setattr(processes.sys, "platform", "win32")
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    monkeypatch.setenv("ProgramFiles", r"C:\Program Files")
    monkeypatch.setenv("ProgramFiles(x86)", r"C:\Program Files (x86)")
    signers = {}
    monkeypatch.setattr(processes, "_signer", lambda exe: signers.get(exe))
    monkeypatch.setattr(processes, "_is_this_agent", lambda exe: exe.endswith("Downloads\\StayQrious-Classroom-Setup.exe"))
    return processes, signers


def test_renamed_programs_are_not_trusted_by_name(windows):
    processes, signers = windows
    rules = processes.for_platform(DEFAULT_POLICY["processes"])
    user = r"C:\Users\student\Downloads"
    keep = [
        ("chrome.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        ("explorer.exe", r"C:\Windows\explorer.exe"),
        ("svchost.exe", r"C:\Windows\System32\svchost.exe"),
        ("SearchHost.exe", r"C:\Windows\SystemApps\MicrosoftWindows.Client.CBS_cw5n1h2txyewy\SearchHost.exe"),
        ("msedgewebview2.exe", r"C:\Program Files (x86)\Microsoft\EdgeWebView\Application\131.0\msedgewebview2.exe"),
        ("StayQrious-Classroom-Setup.exe", user + r"\StayQrious-Classroom-Setup.exe"),  # the real setup file
    ]
    for name, exe in keep:
        assert not processes.should_close(name, rules, exe), exe
    renamed = [
        ("chrome.exe", user + r"\chrome.exe"),
        ("explorer.exe", user + r"\explorer.exe"),
        ("svchost.exe", r"C:\Windows\System32\spool\drivers\color\svchost.exe"),  # writable by users
        ("svchost.exe", r"C:\Windows\Temp\svchost.exe"),
        ("StayQrious-Classroom-Setup.exe", user + r"\game\StayQrious-Classroom-Setup.exe"),
    ]
    for name, exe in renamed:
        assert processes.should_close(name, rules, exe), exe


def test_chrome_installed_for_one_user_is_recognised_by_its_signature(windows):
    processes, signers = windows
    rules = processes.for_platform(DEFAULT_POLICY["processes"])
    chrome = r"C:\Users\student\AppData\Local\Google\Chrome\Application\chrome.exe"
    assert processes.should_close("chrome.exe", rules, chrome)  # unsigned: a renamed program
    signers[chrome] = "google llc"
    assert not processes.should_close("chrome.exe", rules, chrome)
    google_drive = r"C:\Users\student\Downloads\chrome.exe"
    signers[google_drive] = "microsoft corporation"  # a Microsoft-signed game renamed to chrome.exe
    assert processes.should_close("chrome.exe", rules, google_drive)


def test_windows_own_names_need_windows_own_folders(windows):
    processes, signers = windows
    rules = processes.for_platform(DEFAULT_POLICY["processes"])
    game = r"C:\Users\student\Downloads\explorer.exe"
    signers[game] = "microsoft corporation"  # Microsoft signs games too
    assert processes.should_close("explorer.exe", rules, game)
    defender = r"C:\ProgramData\Microsoft\Windows Defender\Platform\4.18\DefenderSessionHelper.exe"
    assert not processes.should_close("DefenderSessionHelper.exe", rules, defender)


def test_allow_entries_can_name_a_publisher(windows):
    processes, signers = windows
    rules = {"mode": "allowlist", "allow": ["zoom.exe@Zoom Video Communications, Inc."]}
    zoom = r"C:\Users\student\AppData\Roaming\Zoom\bin\Zoom.exe"
    assert processes.should_close("Zoom.exe", rules, zoom)
    signers[zoom] = "zoom video communications, inc."
    assert not processes.should_close("Zoom.exe", rules, zoom)
    game = r"C:\Users\student\Downloads\zoom.exe"
    signers[game] = "microsoft corporation"  # signed, but not by Zoom
    assert processes.should_close("zoom.exe", rules, game)
    assert not processes.should_close("zoom.exe", rules, r"C:\Program Files\Zoom\bin\Zoom.exe")  # admin-installed


def test_names_alone_still_decide_on_macos_and_linux(monkeypatch):
    from sq_classroom import processes

    monkeypatch.setattr(processes.sys, "platform", "darwin")
    assert not processes.should_close("finder", {"mode": "allowlist"}, "/Users/x/finder")
