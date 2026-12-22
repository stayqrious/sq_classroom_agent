"""Build-time settings.

The values below are baked into the executable. Environment variables override
them, which is meant for development and tests: on a student's machine the agent
runs as a system service, so only an administrator can change its environment.
"""

import os
import sys
from pathlib import Path

# Only the Cloudflare production build has the policy signing secret. Release
# clients pin its public key. A development environment cannot clear that pin.
try:
    from .build_policy_key import POLICY_PUBLIC_KEY_HEX
except ImportError:
    POLICY_PUBLIC_KEY_HEX = ""

PLAIN_POLICY_URL = "https://stayqrious-classroom.pages.dev/policy.json"
SIGNED_POLICY_URL = "https://stayqrious-classroom.pages.dev/policy.signed.json"
DEFAULT_POLICY_URL = SIGNED_POLICY_URL if POLICY_PUBLIC_KEY_HEX else PLAIN_POLICY_URL
POLICY_URL = os.environ.get("SQ_CLASSROOM_POLICY_URL", DEFAULT_POLICY_URL)
PUBLIC_KEY_HEX = POLICY_PUBLIC_KEY_HEX or os.environ.get("SQ_CLASSROOM_PUBLIC_KEY", "")


# Automatic updates of the agent itself (sq_classroom/updater.py). CI publishes each new version,
# with a signed manifest (latest.json), as a release of this repository, which must be public so
# laptops can download it. The public
# key that checks the signature is embedded at build time from the UPDATE_SIGNING_KEY GitHub
# secret (sq_classroom/build_keys.py, not in git); a build without it never updates itself.
RELEASES_REPO = "stayqrious/sq_classroom_agent"
DEFAULT_UPDATE_URL = f"https://github.com/{RELEASES_REPO}/releases/latest/download/latest.json"
UPDATE_URL = os.environ.get("SQ_CLASSROOM_UPDATE_URL", DEFAULT_UPDATE_URL)
try:
    from .build_keys import UPDATE_PUBLIC_KEY_HEX as DEFAULT_UPDATE_PUBLIC_KEY_HEX
except ImportError:
    DEFAULT_UPDATE_PUBLIC_KEY_HEX = ""
UPDATE_PUBLIC_KEY_HEX = os.environ.get("SQ_CLASSROOM_UPDATE_PUBLIC_KEY", DEFAULT_UPDATE_PUBLIC_KEY_HEX)
UPDATE_CHECK_SECONDS = 15 * 60  # how often to look for a new version (outside class hours only)
UPDATE_HEALTHY_AFTER_SECONDS = 30  # a new version counts as working after running this long
UPDATE_HEALTH_TIMEOUT_SECONDS = 300  # ...and is rolled back if it hasn't by then

REFRESH_SECONDS = 60  # how often to re-fetch the policy (also refreshes the time)
UNKNOWN_TIME_REFRESH_SECONDS = 30  # how often to try while the time is unknown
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
