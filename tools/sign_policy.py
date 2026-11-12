"""Create the signing key and sign policies for the Cloudflare Worker.

    python tools/sign_policy.py keygen --out policy-signing.key
        Writes the private key (keep it secret, never commit it) and prints the
        public key to bake into the agent (SQ_CLASSROOM_PUBLIC_KEY / config.PUBLIC_KEY_HEX).

    python tools/sign_policy.py sign tools/example_policy.json --key policy-signing.key > envelope.json
        Validates the policy and prints the signed envelope to upload to the Worker:
        curl -X PUT --data-binary @envelope.json -H "Authorization: Bearer $ADMIN_TOKEN" https://<worker>/v1/policy
"""

import argparse
import base64
import json
import os
import sys
from pathlib import Path

from nacl.signing import SigningKey

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sq_classroom.policy import validate  # noqa: E402


def keygen(out: Path) -> None:
    if out.exists():
        sys.exit(f"{out} already exists; refusing to overwrite a signing key")
    key = SigningKey.generate()
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(key.encode().hex())
    print(f"private key written to {out}")
    print(f"public key: {key.verify_key.encode().hex()}")


def sign(policy_path: Path, key_path: Path) -> dict:
    policy = validate(json.loads(policy_path.read_text()))
    raw = json.dumps(policy, separators=(",", ":"), sort_keys=True).encode()
    key = SigningKey(bytes.fromhex(key_path.read_text().strip()))
    return {
        "payload": base64.b64encode(raw).decode(),
        "sig": base64.b64encode(key.sign(raw).signature).decode(),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    kg = sub.add_parser("keygen")
    kg.add_argument("--out", type=Path, required=True)
    sg = sub.add_parser("sign")
    sg.add_argument("policy", type=Path)
    sg.add_argument("--key", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "keygen":
        keygen(args.out)
    else:
        print(json.dumps(sign(args.policy, args.key)))


if __name__ == "__main__":
    main()
