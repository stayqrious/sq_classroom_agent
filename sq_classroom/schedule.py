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


def offline_remaining(schedule: dict, uptime: float) -> float | None:
    """Seconds of restriction remaining without a trusted time. None means unbounded."""
    if schedule.get("when_time_unknown") == "allow":
        return 0
    minutes = schedule.get("offline_limit_minutes")
    if minutes is None:
        return None
    return max(0, minutes * 60 - uptime)


def active_now(schedule: dict, now_utc: dt.datetime | None, uptime: float = 0) -> bool:
    """Whether class rules apply. With the time unknown (None), the policy decides:
    ``when_time_unknown`` is "restrict" (the default) or "allow"."""
    if now_utc is None:
        remaining = offline_remaining(schedule, uptime)
        return remaining is None or remaining > 0
    return is_active(schedule, now_utc)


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


_DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _days_text(days) -> str:
    """[1, 2, 3, 4, 5] -> "Mon-Fri"; [1, 3, 6, 7] -> "Mon, Wed, Sat, Sun"."""
    days, parts, i = sorted(set(days)), [], 0
    while i < len(days):
        j = i
        while j + 1 < len(days) and days[j + 1] == days[j] + 1:
            j += 1
        first, last = _DAY_NAMES[days[i] - 1], _DAY_NAMES[days[j] - 1]
        parts.append(first if i == j else f"{first}, {last}" if j == i + 1 else f"{first}-{last}")
        i = j + 1
    return ", ".join(parts)


def describe(schedule: dict, now_utc: dt.datetime | None = None) -> str:
    """Class hours for people, e.g. "Mon-Fri 09:30-14:30 IST"."""
    if not schedule["windows"]:
        return "no class hours set"
    moment = now_utc or dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)  # only for the zone's abbreviation
    zone = moment.astimezone(ZoneInfo(schedule["timezone"])).tzname()
    hours = "; ".join(f"{_days_text(w['days'])} {w['start']}-{w['end']}" for w in schedule["windows"])
    return f"{hours} {zone}"
