import datetime as dt

from sq_classroom import schedule
from sq_classroom.trusted_time import Clock

DATE = "Thu, 12 Nov 2026 10:00:00 GMT"
SERVER = dt.datetime(2026, 11, 12, 10, 0, tzinfo=dt.timezone.utc)


class Counter:
    def __init__(self, value=1000.0):
        self.value = value

    def __call__(self):
        return self.value


def test_time_comes_from_the_server_and_the_uptime_counter_only():
    counter = Counter()
    clock = Clock(counter=counter, boot=lambda: "boot-1")
    assert clock.now() is None  # nothing from the server yet; the device clock is never used
    clock.sync(DATE)
    counter.value += 90 * 60  # an hour and a half later, whatever the device clock says
    assert clock.now() == SERVER + dt.timedelta(minutes=90)


def test_a_restarted_agent_keeps_the_time_until_a_reboot(tmp_path):
    state, counter = tmp_path / "trusted_time.json", Counter()
    Clock(state, counter=counter, boot=lambda: "boot-1").sync(DATE)

    counter.value += 60
    assert Clock(state, counter=counter, boot=lambda: "boot-1").now() == SERVER + dt.timedelta(seconds=60)

    assert Clock(state, counter=counter, boot=lambda: "boot-2").now() is None  # rebooted
    assert Clock(state, counter=Counter(5.0), boot=lambda: "boot-1").now() is None  # counter started over
    assert Clock(state, counter=counter, boot=lambda: "").now() is None  # can't tell: don't trust it


def test_bad_or_missing_server_dates_are_ignored():
    clock = Clock(counter=Counter(), boot=lambda: "b")
    for value in (None, "", "not a date"):
        clock.sync(value)
    assert clock.now() is None


def test_unknown_time_follows_the_policy():
    sched = {"timezone": "Asia/Kolkata", "windows": [{"days": [1], "start": "09:00", "end": "10:00"}]}
    assert schedule.active_now(sched, None) is True  # default: restrict
    assert schedule.active_now({**sched, "when_time_unknown": "allow"}, None) is False
