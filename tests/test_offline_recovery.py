import copy

import pytest

from sq_classroom.agent import Agent
from sq_classroom.default_policy import DEFAULT_POLICY
from sq_classroom.policy import PolicyError, validate
from sq_classroom.schedule import active_now, offline_remaining
from sq_classroom.trusted_time import Clock


def test_timeout_resets_only_on_boot_and_resync_restores_schedule():
    uptime = [1799]
    clock = Clock(counter=lambda: uptime[0])
    policy = copy.deepcopy(DEFAULT_POLICY)
    policy["schedule"]["offline_limit_minutes"] = 30
    calls = []

    class Store:
        def load(self):
            calls.append("fetch")
            return policy, "cache"

    class Chrome:
        def apply(self, _):
            calls.append("apply")

        def clear(self, _):
            calls.append("clear")

    def start():
        return Agent(Store(), Chrome(), clock, enforce_processes=lambda _: [],
                     monotonic=lambda: uptime[0])

    agent = start()
    agent.tick()
    assert calls == ["fetch", "apply"]
    uptime[0] = 1800
    agent.tick()
    assert calls[-1] == "clear"
    agent = start()
    agent.tick()
    assert calls[-2:] == ["fetch", "clear"]
    uptime[0] += 30
    agent.tick()
    assert calls[-2:] == ["fetch", "clear"]
    clock.sync("Thu, 12 Nov 2026 05:00:00 GMT")
    agent.tick()
    assert calls[-1] == "apply"
    uptime[0] += 7 * 3600
    agent.tick()
    assert calls[-1] == "clear"


def test_legacy_and_allow_modes():
    assert offline_remaining({}, 99999) is None
    assert active_now({}, None, 99999)
    assert not active_now({"when_time_unknown": "allow", "offline_limit_minutes": 30}, None, 1)
    assert offline_remaining({"offline_limit_minutes": 30}, 900) == 900


@pytest.mark.parametrize("value", [0, -1, 1441, True, None, "30", 1.5])
def test_invalid_offline_limits(value):
    policy = copy.deepcopy(DEFAULT_POLICY)
    policy["schedule"]["offline_limit_minutes"] = value
    with pytest.raises(PolicyError):
        validate(policy)
