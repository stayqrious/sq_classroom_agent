"""Main loop: refresh the policy, apply it during class hours, remove it afterwards."""

import logging
import time
from collections.abc import Callable

from . import config, schedule
from .class_start import ClassStart
from .chrome_policy import ChromePolicyBackend
from .policy import PolicyStore
from .trusted_time import Clock

log = logging.getLogger(__name__)


class Agent:
    def __init__(
        self,
        store: PolicyStore,
        chrome: ChromePolicyBackend,
        clock: Clock,
        enforce_processes: Callable[[dict], list[str]] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        updater=None,
    ):
        self.store = store
        self.chrome = chrome
        self.clock = clock
        self.class_start = ClassStart(monotonic)
        self.enforce_processes = enforce_processes or self.class_start
        self.monotonic = monotonic
        self.updater = updater
        self.policy: dict | None = None
        self.source = ""
        self._last_refresh = float("-inf")
        self._was_active: bool | None = None
        self._time_unknown = False

    def refresh_if_due(self) -> None:
        # While the time is unknown, keep trying the server: its reply carries the time.
        interval = config.REFRESH_SECONDS if self.clock.now() is not None else config.UNKNOWN_TIME_REFRESH_SECONDS
        if self.monotonic() - self._last_refresh < interval:
            return
        policy, source = self.store.load()
        if self.policy is None or policy["version"] != self.policy["version"] or source != self.source:
            log.info("using %s policy v%s", source, policy["version"])
        self.policy, self.source = policy, source
        self._last_refresh = self.monotonic()

    def tick(self) -> float:
        """Run one cycle and return how long to sleep before the next."""
        self.refresh_if_due()
        now = self.clock.now()
        active = schedule.active_now(self.policy["schedule"], now, self.clock.uptime())
        if (now is None) != self._time_unknown:
            self._time_unknown = now is None
            if now is None:
                rules = "apply" if active else "don't apply"
                log.info("time unknown until the policy server can be reached; class rules %s", rules)
            else:
                log.info("time from the policy server: %s", now.isoformat(timespec="seconds"))
        if active != self._was_active:
            if now is None and not active:
                log.info("Offline restrictions lifted. Connect to the internet to restore the timetable.")
            else:
                log.info("class hours %s", "started" if active else "not active")
            self._was_active = active

        if self.updater is not None:
            self.updater.report_healthy_if_due()

        if active:
            if self.chrome.apply(self.policy["chrome"]):
                log.info("Chrome policy applied")
            closed = self.enforce_processes(self.policy["processes"])
            if closed:
                log.info("closed: %s", ", ".join(closed))
            return config.ACTIVE_TICK_SECONDS

        self.class_start.reset()
        if self.chrome.clear(self.policy["chrome"]):
            log.info("Chrome policy removed")
        self._check_for_update()  # only outside class hours, so class is never interrupted
        if now is None:
            return config.IDLE_TICK_MAX_SECONDS
        until = schedule.seconds_until_change(self.policy["schedule"], now)
        if self.enforce_processes is self.class_start:
            self.class_start.approaching(until)
        return max(1.0, min(config.IDLE_TICK_MAX_SECONDS, until if until is not None else config.IDLE_TICK_MAX_SECONDS))

    def _check_for_update(self) -> None:
        if self.updater is None:
            return
        try:
            message = self.updater.check_if_due()
        except Exception as exc:  # a failed check never stops the agent; it tries again later
            log.warning("update check failed: %s", exc)
            return
        if message:
            log.info(message)

    def run_forever(self, sleep: Callable[[float], None] = time.sleep) -> None:
        while True:
            try:
                delay = self.tick()
            except Exception:  # keep the service alive; the next tick retries
                log.exception("tick failed")
                delay = config.ACTIVE_TICK_SECONDS
            sleep(delay)
