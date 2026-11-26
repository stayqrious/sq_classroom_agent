import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from sq_classroom.schedule import describe, is_active, seconds_until_change

IST = ZoneInfo("Asia/Kolkata")
# A fixed schedule, so these tests don't change when the published class hours do.
SCHEDULE = {
    "timezone": "Asia/Kolkata",
    "windows": [{"days": [1, 2, 3, 4, 5], "start": "09:30", "end": "14:30"}],
    "skip_dates": [],
}


def ist(*args):
    return dt.datetime(*args, tzinfo=IST).astimezone(dt.timezone.utc)


@pytest.mark.parametrize(
    "moment, expected",
    [
        (ist(2026, 11, 12, 9, 29), False),  # Thursday, before class
        (ist(2026, 11, 12, 9, 30), True),
        (ist(2026, 11, 12, 14, 29), True),
        (ist(2026, 11, 12, 14, 30), False),  # end is exclusive
        (ist(2026, 11, 14, 10, 0), False),  # Saturday
        (ist(2026, 11, 15, 10, 0), False),  # Sunday
        (ist(2026, 11, 16, 10, 0), True),  # Monday
    ],
)
def test_weekday_class_hours(moment, expected):
    assert is_active(SCHEDULE, moment) is expected


def test_skip_dates():
    schedule = {**SCHEDULE, "skip_dates": ["2026-11-12"]}
    assert not is_active(schedule, ist(2026, 11, 12, 10, 0))


def test_device_timezone_does_not_matter():
    # 04:00 UTC is 09:30 in India, whatever timezone the device is set to.
    assert is_active(SCHEDULE, dt.datetime(2026, 11, 12, 4, 0, tzinfo=dt.timezone.utc))


def test_seconds_until_change():
    assert seconds_until_change(SCHEDULE, ist(2026, 11, 12, 9, 0)) == 30 * 60
    assert seconds_until_change(SCHEDULE, ist(2026, 11, 12, 14, 0)) == 30 * 60
    friday_evening = ist(2026, 11, 13, 15, 0)
    monday_morning = ist(2026, 11, 16, 9, 30)
    assert seconds_until_change(SCHEDULE, friday_evening) == (monday_morning - friday_evening).total_seconds()


def test_no_windows_means_no_change():
    assert seconds_until_change({**SCHEDULE, "windows": []}, ist(2026, 11, 12, 9, 0)) is None


def test_describe_reads_like_a_timetable():
    sched = {"timezone": "Asia/Kolkata", "windows": [{"days": [1, 2, 3, 4, 5], "start": "09:30", "end": "14:30"}]}
    assert describe(sched) == "Mon-Fri 09:30-14:30 IST"
    sched["windows"] = [{"days": [1, 3], "start": "10:00", "end": "12:00"}, {"days": [6, 7, 5], "start": "09:00", "end": "11:00"}]
    assert describe(sched) == "Mon, Wed 10:00-12:00; Fri-Sun 09:00-11:00 IST"
    sched["windows"] = []
    assert describe(sched) == "no class hours set"
