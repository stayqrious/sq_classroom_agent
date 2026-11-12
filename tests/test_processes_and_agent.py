import datetime as dt
from zoneinfo import ZoneInfo

from sq_classroom import config
from sq_classroom.agent import Agent
from sq_classroom.default_policy import DEFAULT_POLICY
from sq_classroom.policy import Clock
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
    assert not should_close("chrome.exe", cfg)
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

    def clear(self):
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
    clock = Clock(time_fn=lambda: moment)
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
