"""Optional Sentry issues. Only fixed error categories and code locations leave the agent."""

import logging
import os
import sys
import tempfile
import time
from pathlib import Path

from . import __version__

try:
    from .build_sentry import SENTRY_DSN
except ImportError:
    SENTRY_DSN = ""

NOTICE = (
    "Optional diagnostics for this device\n\n"
    "Send technical warnings and errors to StayQrious through Sentry to help fix problems? "
    "Reports contain the error category, severity, code location, app version, operating system "
    "and event time. Sentry receives your IP address when connecting. No names, account or device "
    "IDs, screenshots, file paths, browsing history, app lists or raw logs are included.\n\n"
    "Yes sends reports. No skips them. Either choice keeps classroom features working. "
    "An administrator can change this later. https://sentry.io/privacy/"
)

# Match the original logging template only. Never format a record or send its arguments.
CATEGORIES = {
    "ignoring cached policy: %s": "Invalid policy cache",
    "could not fetch policy: %s": "Policy download or validation failed",
    "remote policy v%s has expired": "Expired policy",
    "remote policy v%s is older than cached v%s": "Outdated policy",
    "update check failed: %s": "Update check failed",
    "tick failed": "Classroom cycle failed",
    "unreadable state file %s; starting fresh": "Unreadable Chrome state",
    "%s took too long": "Update installer timed out",
    "the new version's install failed": "Update installation failed",
    "could not run the new version: %s": "Update launch failed",
    "version %s didn't start working; reinstalling %s": "Update rollback",
    "installation failed": "Agent installation failed",
    "service command failed": "Service stopped unexpectedly",
}
MODULES = {"agent", "policy", "updater", "chrome_policy", "processes", "installer", "service"}
SETTING = "sentry.choice"


def choice(directory: Path, *, default: str = "off") -> str:
    try:
        value = (directory / SETTING).read_bytes()
    except FileNotFoundError:
        return default
    except OSError:
        return "off"
    return "on" if value == b"on" else "off"


def save(directory: Path, value: str) -> None:
    if value not in ("on", "off"):
        raise ValueError("Expected on or off")
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as handle:
        tmp = Path(handle.name)
        handle.write(value.encode("ascii"))
    try:
        tmp.chmod(0o644)
        os.replace(tmp, directory / SETTING)
    finally:
        tmp.unlink(missing_ok=True)


def _only_report_fields(event, hint):
    # The SDK can enrich an event after capture, e.g. with host name or contexts.
    fields = ("event_id", "timestamp", "level", "message", "fingerprint", "release", "platform")
    report = {key: event[key] for key in fields if key in event}
    report["tags"] = {key: event["tags"][key] for key in ("os", "component", "line")}
    return report


def _client():
    # No global init, integrations, automatic exception capture, sessions or tracing.
    from sentry_sdk import Client

    return Client(dsn=SENTRY_DSN, release="sq-classroom@" + __version__, server_name="classroom",
                  default_integrations=False, auto_enabling_integrations=False,
                  auto_session_tracking=False, send_client_reports=False, spotlight=False,
                  include_local_variables=False, include_source_context=False, max_breadcrumbs=0,
                  before_send=_only_report_fields, shutdown_timeout=2)


class Reports(logging.Handler):
    """A disabled or unavailable reporter can never interrupt classroom operation."""

    def __init__(self, directory: Path):
        super().__init__(logging.WARNING)
        self.directory = directory
        self.client = None
        self.last = {}

    def emit(self, record):
        try:
            component = record.name.removeprefix("sq_classroom.")
            if component not in MODULES or record.levelno < logging.WARNING:
                return
            if not SENTRY_DSN or choice(self.directory) != "on":
                return
            level = "error" if record.levelno >= logging.ERROR else "warning"
            category = CATEGORIES.get(record.msg, "Classroom " + level)
            line = int(record.lineno)
            key = (component, category, line)
            now = time.monotonic()
            if now - self.last.get(key, float("-inf")) < 3600:
                return
            self.last[key] = now
            if self.client is None:
                self.client = _client()
            self.client.capture_event({
                "message": category, "level": level, "release": "sq-classroom@" + __version__,
                "platform": "python", "fingerprint": [component, category, str(line)],
                "tags": {"os": sys.platform, "component": component, "line": str(line)},
            })
        except Exception:
            # Do not report failures of the reporter back to itself.
            return

    def close(self):
        if self.client is not None:
            try:
                self.client.close(timeout=2)
            except Exception:
                pass
            self.client = None
        super().close()
