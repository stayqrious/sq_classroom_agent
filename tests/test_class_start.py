from types import SimpleNamespace

import pytest

from sq_classroom import class_start


@pytest.fixture
def session(monkeypatch):
    events, apps = [], []
    now = [0]
    monkeypatch.setattr(class_start, "notify", lambda: events.append("notice"))
    monkeypatch.setattr(class_start, "request_quit", lambda p: events.append("quit"))
    monkeypatch.setattr(class_start.processes, "disallowed", lambda rules: apps)
    apps.append(SimpleNamespace(pid=7, info={"name": "editor"}, create_time=lambda: 1,
                                is_running=lambda: True, kill=lambda: events.append("force")))
    return class_start.ClassStart(lambda: now[0]), now, apps, events


def test_warn_quit_and_wait_before_forcing(session):
    enforce, now, apps, events = session
    for now[0] in (0, 18, 19):
        assert enforce({}) == []
    assert events == ["notice"]
    for now[0] in (20, 25, 34):
        assert enforce({}) == []
    assert events == ["notice", "quit"]
    now[0] = 35
    assert enforce({}) == ["editor"]
    assert events[-1] == "force"


def test_no_stale_force_on_pid_reuse_or_policy_change(session):
    enforce, now, apps, events = session
    enforce({})
    now[0] = 20
    enforce({})
    apps[0].create_time = lambda: 2
    now[0] = 36
    enforce({})
    apps.clear()
    now[0] = 70
    enforce({})
    assert events == ["notice", "quit", "quit"]
    assert not enforce.pending


def test_failed_notification_and_restart(session, monkeypatch):
    enforce, now, apps, events = session
    def fail(*args):
        raise OSError("no desktop")
    monkeypatch.setattr(class_start, "notify", fail)
    monkeypatch.setattr(class_start, "request_quit", fail)
    enforce({})
    now[0] = 20
    enforce({})
    assert enforce.pending
    enforce.reset()
    now[0] = 80
    enforce({})
    assert not enforce.pending and not events


def test_windows_normal_request_omits_force(monkeypatch):
    calls = []
    monkeypatch.setattr(class_start.sys, "platform", "win32")
    monkeypatch.setenv("SystemRoot", "Windows")
    monkeypatch.setattr(class_start.subprocess, "run", lambda args, **kw: calls.append(args))
    class_start.request_quit(SimpleNamespace(pid=99))
    assert calls[0][1:] == ["/PID", "99"]


def test_advance_warning_only_once_per_window(monkeypatch):
    notices = []
    monkeypatch.setattr(class_start, "notify", notices.append)
    start = class_start.ClassStart(lambda: 0)
    for seconds in (180, 120, 90, 2, None, 150, 110, 90):
        start.approaching(seconds)
    assert len(notices) == 2
