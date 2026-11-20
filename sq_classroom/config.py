"""Build-time settings.

The values below are baked into the executable. Environment variables override
them, which is meant for development and tests: on a student's machine the agent
runs as a system service, so only an administrator can change its environment.
"""

import os
import sys
from pathlib import Path

# The policy file: site/policy.json in this repository, published by Cloudflare Pages.
DEFAULT_POLICY_URL = "https://stayqrious-classroom.pages.dev/policy.json"
POLICY_URL = os.environ.get("SQ_CLASSROOM_POLICY_URL", DEFAULT_POLICY_URL)

# Optional: Ed25519 public key (hex) from tools/sign_policy.py. When set, only signed
# policies are accepted; when empty (the default), the plain JSON file is accepted.
PUBLIC_KEY_HEX = os.environ.get("SQ_CLASSROOM_PUBLIC_KEY", "")

# Regex for the only Google accounts allowed to sign in to Chrome during class,
# e.g. r".*@yourschool\.edu". Empty leaves sign-in unrestricted in the default policy.
EDU_SIGNIN_PATTERN = os.environ.get("SQ_CLASSROOM_EDU_SIGNIN_PATTERN", "")

REFRESH_SECONDS = 600  # how often to re-fetch the policy
ACTIVE_TICK_SECONDS = 2  # enforcement interval during class hours
IDLE_TICK_MAX_SECONDS = 30  # longest sleep outside class hours
HTTP_TIMEOUT_SECONDS = 10


def data_dir() -> Path:
    """Machine-wide directory for the cached policy, state and logs."""
    override = os.environ.get("SQ_CLASSROOM_DATA_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "StayQrious" / "Classroom"
    if sys.platform == "darwin":
        return Path("/Library/Application Support/StayQrious/Classroom")
    return Path("/var/lib/sq-classroom")
