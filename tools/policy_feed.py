"""Build the signed Cloudflare feed, or pin its verified public key in release builds."""

import argparse
import base64
import datetime as dt
import json
import os
import sys
from pathlib import Path

from nacl.signing import SigningKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sq_classroom.config import SIGNED_POLICY_URL  # noqa: E402
from sq_classroom.policy import http_fetcher, is_expired, validate, verify_envelope  # noqa: E402


def _source_policy(source):
    policy = validate(json.loads(source.read_text()))
    if is_expired(policy, dt.datetime.now(dt.timezone.utc)):
        raise ValueError("Cannot publish or pin an expired classroom policy")
    return policy


def publish(site, secret):
    if not secret:
        raise ValueError("Set POLICY_SIGNING_KEY in production Pages build secrets")
    key = SigningKey(bytes.fromhex(secret))
    policy = _source_policy(site / "policy.json")
    raw = json.dumps(policy, sort_keys=True, separators=(",", ":")).encode()
    envelope = {"payload": base64.b64encode(raw).decode(),
                "sig": base64.b64encode(key.sign(raw).signature).decode()}
    (site / "policy.signed.json").write_text(json.dumps(envelope))
    print("Public verification key", key.verify_key.encode().hex())


def pin(public, fetch, source, target):
    if not public:
        raise ValueError("Set POLICY_PUBLIC_KEY before building releases")
    public = bytes.fromhex(public).hex()
    body, _ = fetch()
    remote = verify_envelope(json.loads(body), public)
    if remote != _source_policy(source):
        raise ValueError("Signed feed differs from this revision. Wait for Pages and retry.")
    target.write_text(f'POLICY_PUBLIC_KEY_HEX = "{public}"\n')


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("publish", "pin"))
    args = parser.parse_args()
    if args.action == "publish":
        publish(ROOT / "site", os.environ.get("POLICY_SIGNING_KEY", ""))
    else:
        pin(os.environ.get("POLICY_PUBLIC_KEY", ""), http_fetcher(SIGNED_POLICY_URL, 15),
            ROOT / "site/policy.json", ROOT / "sq_classroom/build_policy_key.py")
