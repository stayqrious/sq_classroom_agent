"""Class-hours schedule, evaluated in the policy's timezone."""

import datetime as dt
from zoneinfo import ZoneInfo


def _windows_on(schedule: dict, day: dt.date):
    """Yield (start, end) local times of the windows that apply on ``day``."""
    if day.isoformat() in schedule.get("skip_dates", []):
        return
    for window in schedule["windows"]:
        if day.isoweekday() in window["days"]:
            yield dt.time.fromisoformat(window["start"]), dt.time.fromisoformat(window["end"])


def is_active(schedule: dict, now_utc: dt.datetime) -> bool:
    """True when ``now_utc`` falls inside a class window."""
    local = now_utc.astimezone(ZoneInfo(schedule["timezone"]))
    return any(start <= local.time() < end for start, end in _windows_on(schedule, local.date()))


def seconds_until_change(schedule: dict, now_utc: dt.datetime, horizon_days: int = 8) -> float | None:
    """Seconds until the next window starts or ends, or None if nothing changes within the horizon."""
    tz = ZoneInfo(schedule["timezone"])
    local = now_utc.astimezone(tz)
    edges = []
    for offset in range(horizon_days):
        day = local.date() + dt.timedelta(days=offset)
        for start, end in _windows_on(schedule, day):
            edges.append(dt.datetime.combine(day, start, tz))
            edges.append(dt.datetime.combine(day, end, tz))
    future = [edge for edge in edges if edge > local]
    return (min(future) - local).total_seconds() if future else None
