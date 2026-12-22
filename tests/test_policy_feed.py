import json
import shutil
from pathlib import Path

import pytest
from nacl.signing import SigningKey

from sq_classroom.policy import PolicyStore
from sq_classroom.trusted_time import Clock
from tools.policy_feed import pin, publish


@pytest.fixture
def feed(tmp_path):
    source = tmp_path / "policy.json"
    shutil.copyfile(Path("site/policy.json"), source)
    key = SigningKey.generate()
    publish(tmp_path, key.encode().hex())
    return (key.verify_key.encode().hex(), lambda: ((tmp_path / "policy.signed.json").read_bytes(), None),
            source, tmp_path / "build_policy_key.py")


def test_pin_published_feed(feed):
    public, fetch, source, target = feed
    pin(*feed)
    assert target.read_text() == f'POLICY_PUBLIC_KEY_HEX = "{public}"\n'
    assert json.loads(source.read_text()) == json.loads(Path("site/policy.json").read_text())


def test_require_matching_key_and_revision(feed):
    public, fetch, source, target = feed
    for wrong in ("", "00" * 32):
        with pytest.raises(ValueError):
            pin(wrong, fetch, source, target)
    source.write_text(json.dumps({**json.loads(source.read_text()), "version": 999}))
    with pytest.raises(ValueError):
        pin(*feed)
    assert not target.exists()


def test_plain_response_cannot_set_clock_or_cache(feed, tmp_path):
    public, _, source, _ = feed
    clock = Clock()
    cache = tmp_path / "cache.json"
    fetch = lambda: (source.read_bytes(), "Thu, 12 Nov 2026 10:00:00 GMT")
    assert PolicyStore(fetch, public, cache, clock).load()[1] == "default"
    assert not cache.exists() and clock.now() is None


def test_no_private_key_no_publish(tmp_path):
    with pytest.raises(ValueError):
        publish(tmp_path, "")


def test_local_ci_fixture_isolated_from_production_cache(feed, tmp_path, monkeypatch):
    from sq_classroom import config
    from sq_classroom.__main__ import _store

    public, _, source, _ = feed
    monkeypatch.setenv("SQ_CLASSROOM_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "PUBLIC_KEY_HEX", public)
    monkeypatch.setattr(config, "POLICY_URL", source.as_uri())
    assert _store(Clock(), source.as_uri()).load()[1] == "remote"
    assert (tmp_path / "local-test-policy.json").exists()
    assert _store(Clock()).load()[1] == "default"
    assert not (tmp_path / "policy.envelope.json").exists()


@pytest.mark.parametrize("zone", ["Unknown/District", "../bad-zone", ""])
def test_unknown_timezone_is_never_published_or_cached(tmp_path, make_policy, sign, public_key_hex, zone):
    bad = make_policy(version=2)
    bad["schedule"]["timezone"] = zone
    (tmp_path / "policy.json").write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="timezone"):
        publish(tmp_path, SigningKey.generate().encode().hex())
    assert not (tmp_path / "policy.signed.json").exists()

    cache = tmp_path / "cache.json"
    previous = json.dumps(sign(make_policy(version=1)))
    cache.write_text(previous)
    clock = Clock()
    fetch = lambda: (json.dumps(sign(bad)).encode(), "Thu, 12 Nov 2026 10:00:00 GMT")
    policy, source = PolicyStore(fetch, public_key_hex, cache, clock).load()
    assert source == "cache" and policy["version"] == 1
    assert cache.read_text() == previous
    assert clock.now() is None


def test_expired_policy_is_not_published_or_pinned(tmp_path, make_policy, sign, public_key_hex):
    expired = make_policy(expires_at="2000-01-01T00:00:00+00:00")
    source = tmp_path / "policy.json"
    source.write_text(json.dumps(expired))
    target = tmp_path / "build_policy_key.py"
    with pytest.raises(ValueError, match="expired"):
        publish(tmp_path, SigningKey.generate().encode().hex())
    fetch = lambda: (json.dumps(sign(expired)).encode(), None)
    with pytest.raises(ValueError, match="expired"):
        pin(public_key_hex, fetch, source, target)
    assert not (tmp_path / "policy.signed.json").exists()
    assert not target.exists()
