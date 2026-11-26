import datetime as dt
import json
from pathlib import Path

import pytest
from nacl.signing import SigningKey

from sq_classroom import policy
from sq_classroom.default_policy import DEFAULT_POLICY
from sq_classroom.policy import Clock, PolicyError, PolicyStore, parse_policy, validate, verify_envelope

PUBLISHED = Path(__file__).resolve().parent.parent / "site" / "policy.json"
NOW = dt.datetime(2026, 11, 12, 4, 0, tzinfo=dt.timezone.utc)


def FixedClock(now=NOW):  # noqa: N802 (reads like the class it stands in for)
    return Clock.fixed(now)


def fetcher_returning(envelope, date=None):
    return lambda: (json.dumps(envelope).encode(), date)


def failing_fetcher():
    raise OSError("network down")


def store(tmp_path, fetcher, public_key_hex, clock=None):
    return PolicyStore(fetcher, public_key_hex, tmp_path / "policy.envelope.json", clock or FixedClock())


def test_default_and_published_policies_are_valid():
    validate(DEFAULT_POLICY)
    validate(json.loads(PUBLISHED.read_text()))


def test_remote_policy_is_used_and_cached(tmp_path, make_policy, sign, public_key_hex):
    envelope = sign(make_policy(version=5))
    policy, source = store(tmp_path, fetcher_returning(envelope), public_key_hex).load()
    assert (source, policy["version"]) == ("remote", 5)
    assert json.loads((tmp_path / "policy.envelope.json").read_text()) == envelope


def test_falls_back_to_cache_when_offline(tmp_path, make_policy, sign, public_key_hex):
    store(tmp_path, fetcher_returning(sign(make_policy(version=5))), public_key_hex).load()
    policy, source = store(tmp_path, failing_fetcher, public_key_hex).load()
    assert (source, policy["version"]) == ("cache", 5)


def test_falls_back_to_default_with_no_cache(tmp_path, public_key_hex):
    policy, source = store(tmp_path, failing_fetcher, public_key_hex).load()
    assert source == "default" and policy is DEFAULT_POLICY


def test_edited_cache_is_rejected(tmp_path, make_policy, sign, public_key_hex):
    store(tmp_path, fetcher_returning(sign(make_policy(version=5))), public_key_hex).load()
    cache = tmp_path / "policy.envelope.json"
    envelope = json.loads(cache.read_text())
    loosened = make_policy(version=5)
    loosened["chrome"]["URLBlocklist"] = []
    envelope["payload"] = sign(loosened)["payload"]  # payload changed, old signature kept
    cache.write_text(json.dumps(envelope))
    _, source = store(tmp_path, failing_fetcher, public_key_hex).load()
    assert source == "default"


def test_policy_signed_with_another_key_is_rejected(tmp_path, make_policy, sign, public_key_hex):
    forged = sign(make_policy(version=99), key=SigningKey.generate())
    _, source = store(tmp_path, fetcher_returning(forged), public_key_hex).load()
    assert source == "default"


def test_older_remote_policy_does_not_replace_cache(tmp_path, make_policy, sign, public_key_hex):
    store(tmp_path, fetcher_returning(sign(make_policy(version=5))), public_key_hex).load()
    policy, source = store(tmp_path, fetcher_returning(sign(make_policy(version=4))), public_key_hex).load()
    assert (source, policy["version"]) == ("cache", 5)


def test_expired_policies_are_not_used(tmp_path, make_policy, sign, public_key_hex):
    expired = sign(make_policy(version=5, expires_at="2026-11-01T00:00:00+00:00"))
    _, source = store(tmp_path, fetcher_returning(expired), public_key_hex).load()
    assert source == "default"


def test_cache_expires_too(tmp_path, make_policy, sign, public_key_hex):
    envelope = sign(make_policy(version=5, expires_at="2026-11-13T00:00:00+00:00"))
    store(tmp_path, fetcher_returning(envelope), public_key_hex).load()
    later = FixedClock(dt.datetime(2026, 11, 14, tzinfo=dt.timezone.utc))
    _, source = store(tmp_path, failing_fetcher, public_key_hex, clock=later).load()
    assert source == "default"


def test_plain_policy_file_is_used_and_cached(tmp_path, make_policy):
    plain = make_policy(version=3)
    policy, source = store(tmp_path, fetcher_returning(plain), "").load()
    assert (source, policy["version"]) == ("remote", 3)
    policy, source = store(tmp_path, failing_fetcher, "").load()  # offline: the cached copy
    assert (source, policy["version"]) == ("cache", 3)


def test_invalid_plain_policy_falls_back(tmp_path, make_policy):
    broken = make_policy()
    broken["schedule"]["windows"][0]["start"] = "nine thirty"
    _, source = store(tmp_path, fetcher_returning(broken), "").load()
    assert source == "default"


def test_signed_builds_reject_plain_policies(tmp_path, make_policy, public_key_hex):
    _, source = store(tmp_path, fetcher_returning(make_policy()), public_key_hex).load()
    assert source == "default"
    with __import__("pytest").raises(PolicyError, match="only accepts signed"):
        parse_policy(make_policy(), public_key_hex)


def test_signed_policy_without_a_configured_key_is_rejected(tmp_path, make_policy, sign):
    _, source = store(tmp_path, fetcher_returning(sign(make_policy())), "").load()
    assert source == "default"


def test_clock_follows_server_date_header(tmp_path, make_policy, sign, public_key_hex):
    clock = Clock(counter=lambda: 500.0, boot=lambda: "boot-1")  # no time known yet
    assert clock.now() is None
    fetch = fetcher_returning(sign(make_policy()), date="Thu, 12 Nov 2026 10:00:00 GMT")
    store(tmp_path, fetch, public_key_hex, clock=clock).load()
    assert clock.now() == dt.datetime(2026, 11, 12, 10, 0, tzinfo=dt.timezone.utc)


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p.update(version="1"),
        lambda p: p["schedule"]["windows"][0].update(start="14:30", end="09:30"),
        lambda p: p["schedule"]["windows"][0].update(days=[0]),
        lambda p: p["schedule"]["windows"][0].update(start="9:30"),
        lambda p: p["processes"].update(mode="everything"),
        lambda p: p["chrome"].update({"bad name": 1}),
        lambda p: p.update(expires_at="2027-01-01T00:00:00"),  # no timezone
    ],
)
def test_validate_rejects_bad_policies(make_policy, change):
    policy = make_policy()
    change(policy)
    with pytest.raises(PolicyError):
        validate(policy)


def test_verify_envelope_rejects_garbage(public_key_hex):
    for envelope in ({}, {"payload": "!!", "sig": "!!"}, None, []):
        with pytest.raises(PolicyError):
            verify_envelope(envelope, public_key_hex)


def test_policy_url_is_cache_busted():
    assert policy.cache_busted("https://x.dev/policy.json", "ab12") == "https://x.dev/policy.json?t=ab12"
    assert policy.cache_busted("https://x.dev/p.json?a=1", "5") == "https://x.dev/p.json?a=1&t=5"
    assert policy.NO_CACHE_HEADERS["Cache-Control"] == "no-cache"


def test_per_platform_process_rules_are_validated():
    good = json.loads(json.dumps(DEFAULT_POLICY))
    validate(good)
    for bad in ({}, {"ios": {"mode": "blocklist"}}, {"windows": {"mode": "maybe"}}, {"windows": {"mode": "allowlist", "allow": "chrome.exe"}}):
        policy_ = json.loads(json.dumps(DEFAULT_POLICY))
        policy_["processes"] = bad
        with pytest.raises(PolicyError):
            validate(policy_)


def test_local_files_are_not_cache_busted():
    assert policy.cache_busted("file:///tmp/policy.json", "5") == "file:///tmp/policy.json"


def test_nothing_expires_while_the_time_is_unknown():
    assert not policy.is_expired({"expires_at": "2000-01-01T00:00:00+00:00"}, None)
    assert policy.is_expired({"expires_at": "2000-01-01T00:00:00+00:00"}, NOW)


def test_when_time_unknown_is_validated():
    bad = json.loads(json.dumps(DEFAULT_POLICY))
    bad["schedule"]["when_time_unknown"] = "maybe"
    with pytest.raises(PolicyError):
        validate(bad)



def test_chrome_profiles_are_never_restricted_by_account():
    # Forced sign-in with an account pattern can make Chrome delete non-matching profiles.
    for chrome in (json.loads(PUBLISHED.read_text())["chrome"], DEFAULT_POLICY["chrome"]):
        assert "BrowserSignin" not in chrome and "RestrictSigninToPattern" not in chrome
