"""Embed only a public HTTPS Sentry DSN in release builds. Never use an API token."""

import os
import re
from pathlib import Path


def embed(dsn: str, target: Path) -> None:
    if dsn and not re.fullmatch(r"https://[a-zA-Z0-9]+@[a-zA-Z0-9.-]+(?::[0-9]+)?/(?:[\w.-]+/)*[0-9]+", dsn):
        raise ValueError("SENTRY_DSN must be a public HTTPS project DSN without a secret")
    target.write_text(f"SENTRY_DSN = {dsn!r}\n", encoding="ascii")


if __name__ == "__main__":
    embed(os.environ.get("SENTRY_DSN", ""), Path(__file__).resolve().parents[1] / "sq_classroom/build_sentry.py")
