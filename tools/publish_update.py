"""Sign and publish agent updates (used by CI). The signing key comes from the
UPDATE_SIGNING_KEY environment variable: 64 hex characters, e.g. from `openssl rand -hex 32`.

    python tools/publish_update.py embed-key
        Write sq_classroom/build_keys.py with the matching public key, so the build checks
        update signatures. Without UPDATE_SIGNING_KEY nothing is written (updates stay off).

    python tools/publish_update.py public-key
        Print the public key.

    python tools/publish_update.py manifest --version 0.1.1 --base-url URL --out latest.json \\
        --file windows=StayQrious-Classroom-Setup.exe --file macos-arm64=... --file macos-x86_64=...
        Write the signed manifest. Each file's URL is BASE_URL/<file name>.
        --percent sets the rollout share (default: UPDATE_ROLLOUT_PERCENT, else 100).

    python tools/publish_update.py is-new --version 0.1.1 --url MANIFEST_URL
        Print "true" if VERSION is newer than the published manifest (or none is published).

    python tools/publish_update.py rollout --url MANIFEST_URL --percent 50 --out latest.json
        Re-sign the published manifest with a new rollout share; prints its version.
"""

import argparse
import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from nacl.signing import SigningKey

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sq_classroom.policy import verify_signed  # noqa: E402
from sq_classroom.updater import parse_version, validate_manifest  # noqa: E402


def signing_key() -> SigningKey:
    value = os.environ.get("UPDATE_SIGNING_KEY", "").strip()
    if not value:
        sys.exit("UPDATE_SIGNING_KEY is not set")
    return SigningKey(bytes.fromhex(value))


def sign(manifest: dict) -> dict:
    raw = json.dumps(validate_manifest(manifest), separators=(",", ":"), sort_keys=True).encode()
    return {"payload": base64.b64encode(raw).decode(), "sig": base64.b64encode(signing_key().sign(raw).signature).decode()}


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "sq-classroom-ci", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
        return json.loads(response.read())


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("embed-key")
    sub.add_parser("public-key")
    m = sub.add_parser("manifest")
    m.add_argument("--version", required=True)
    m.add_argument("--base-url", required=True)
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--file", action="append", required=True, help="KEY=PATH, e.g. windows=Setup.exe")
    m.add_argument("--percent", default=os.environ.get("UPDATE_ROLLOUT_PERCENT") or "100")
    n = sub.add_parser("is-new")
    n.add_argument("--version", required=True)
    n.add_argument("--url", required=True)
    r = sub.add_parser("rollout")
    r.add_argument("--url", required=True)
    r.add_argument("--percent", required=True)
    r.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    if args.command == "embed-key":
        if not os.environ.get("UPDATE_SIGNING_KEY", "").strip():
            print("UPDATE_SIGNING_KEY is not set: this build will not update itself")
            return
        public = signing_key().verify_key.encode().hex()
        (ROOT / "sq_classroom" / "build_keys.py").write_text(
            f'"""Written by CI (tools/publish_update.py embed-key)."""\n\nUPDATE_PUBLIC_KEY_HEX = "{public}"\n')
        print(f"embedded update public key {public}")
    elif args.command == "public-key":
        print(signing_key().verify_key.encode().hex())
    elif args.command == "manifest":
        files = {}
        for item in args.file:
            key, _, path = item.partition("=")
            path = Path(path)
            files[key] = {"url": f"{args.base_url.rstrip('/')}/{path.name}", "sha256": sha256_of(path),
                          "size": path.stat().st_size}
        manifest = {"version": args.version, "rollout_percent": int(args.percent), "files": files}
        args.out.write_text(json.dumps(sign(manifest)))
        print(json.dumps(manifest, indent=2))
    elif args.command == "is-new":
        try:
            document = fetch(args.url)
            published = json.loads(base64.b64decode(document["payload"]))["version"]
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
            published = "0"
        print("true" if parse_version(args.version) > parse_version(published) else "false")
    elif args.command == "rollout":
        manifest = verify_signed(fetch(args.url), signing_key().verify_key.encode().hex())
        manifest["rollout_percent"] = int(args.percent)
        args.out.write_text(json.dumps(sign(manifest)))
        print(manifest["version"])


if __name__ == "__main__":
    main()
