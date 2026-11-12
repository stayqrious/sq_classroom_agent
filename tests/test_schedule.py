import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from sq_classroom.default_policy import DEFAULT_POLICY
from sq_classroom.schedule import is_active, seconds_until_change

IST = ZoneInfo("Asia/Kolkata")
SCHEDULE = DEFAULT_POLICY["schedule"]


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
