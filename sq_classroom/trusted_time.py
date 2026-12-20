"""Time the agent can trust without the device's clock.

The time comes from the policy server (the Date header of each download) and is carried
forward by the system's uptime counter, which changing the clock doesn't touch and which keeps
counting while the device sleeps. The reference is saved, so a restarted agent picks it up
again, unless the device has rebooted since: then the counter has started over, and the time is
unknown until the server can be reached.
"""

import ctypes
import datetime as dt
import email.utils
import json
import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)


def uptime_counter() -> float:
    """Seconds since the system started, including sleep. Not affected by the clock setting."""
    if sys.platform == "win32":
        tick_count = ctypes.windll.kernel32.GetTickCount64  # includes sleep and hibernation
        tick_count.restype = ctypes.c_ulonglong
        return tick_count() / 1000
    if sys.platform == "darwin":
        return time.clock_gettime(time.CLOCK_MONOTONIC)  # keeps counting while asleep on macOS
    return time.clock_gettime(time.CLOCK_BOOTTIME)  # Linux: includes suspend


def boot_id() -> str:
    """An identifier that changes on every boot, or "" if it can't be read."""
    try:
        if sys.platform == "win32":
            import winreg  # noqa: PLC0415

            path = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management\PrefetchParameters"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                return str(winreg.QueryValueEx(key, "BootId")[0])
        if sys.platform == "darwin":
            result = subprocess.run(["/usr/sbin/sysctl", "-n", "kern.bootsessionuuid"],
                                    capture_output=True, text=True, check=True)
            return result.stdout.strip()
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""


class Clock:
    """UTC time from the policy server, carried forward by the uptime counter.

    ``now()`` is None while the time is unknown: before the first download, and after a
    reboot until the server can be reached again.
    """

    def __init__(self, state_path: Path | None = None, counter: Callable[[], float] = uptime_counter,
                 boot: Callable[[], str] = boot_id):
        self._state_path = Path(state_path) if state_path else None
        self._counter = counter
        self._boot = boot
        self._anchor: tuple[float, float] | None = None  # (server time, counter at that moment)
        self._load()

    @classmethod
    def fixed(cls, moment: dt.datetime) -> "Clock":
        """A clock that always reads ``moment`` (for tests)."""
        clock = cls(counter=lambda: 0.0, boot=lambda: "")
        clock._anchor = (moment.timestamp(), 0.0)
        return clock

    def uptime(self) -> float:
        """Elapsed time since boot, including time before the agent started."""
        return self._counter()

    def now(self) -> dt.datetime | None:
        if self._anchor is None:
            return None
        server, at = self._anchor
        return dt.datetime.fromtimestamp(server + (self._counter() - at), dt.timezone.utc)

    def sync(self, http_date: str | None) -> None:
        """Take the time from a server response's Date header."""
        if not http_date:
            return
        try:
            server = email.utils.parsedate_to_datetime(http_date).timestamp()
        except (TypeError, ValueError):
            return
        self._anchor = (server, self._counter())
        self._save()

    def _load(self) -> None:
        if not self._state_path:
            return
        try:
            saved = json.loads(self._state_path.read_text())
            boot, server, at = saved["boot"], float(saved["server"]), float(saved["counter"])
        except (OSError, ValueError, KeyError, TypeError):
            return
        if boot and boot == self._boot() and at <= self._counter():  # same boot: the counter is still valid
            self._anchor = (server, at)

    def _save(self) -> None:
        if not self._state_path or self._anchor is None:
            return
        server, at = self._anchor
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"boot": self._boot(), "server": server, "counter": at}))
            os.replace(tmp, self._state_path)
        except OSError as exc:  # e.g. status run by a user who can't write the data folder
            log.debug("could not save the time reference: %s", exc)
