"""Fetching, verifying and caching the class policy.

The Worker serves an envelope ``{"payload": <base64 JSON>, "sig": <base64 Ed25519 signature>}``.
The payload is signed offline with tools/sign_policy.py, so neither the Worker nor
the device holds the private key. The cache stores the envelope as received and is
verified again on every read, so editing the cached file on the device only makes
the agent fall back to the built-in default.

Order of preference: fresh remote policy, then the last good cached policy, then
the built-in default. A remote policy older than the cached one (a replayed
envelope) is rejected, and so is any policy past its ``expires_at``.
"""

import base64
import binascii
import datetime as dt
import email.utils
import json
import logging
import os
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

from .default_policy import DEFAULT_POLICY

log = logging.getLogger(__name__)

_HHMM_LEN = 5


class PolicyError(ValueError):
    """The policy or its envelope is malformed, unsigned or expired."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PolicyError(message)


def _is_str_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def validate(policy) -> dict:
    """Check the shape of a policy and return it unchanged."""
    _require(isinstance(policy, dict), "policy must be an object")
    _require(isinstance(policy.get("version"), int), "version must be an integer")
    expires = policy.get("expires_at")
    _require(expires is None or isinstance(expires, str), "expires_at must be a string or null")
    if expires is not None:
        try:
            _require(dt.datetime.fromisoformat(expires).tzinfo is not None, "expires_at needs a timezone")
        except ValueError as exc:
            raise PolicyError(f"expires_at is not ISO 8601: {expires!r}") from exc

    schedule = policy.get("schedule")
    _require(isinstance(schedule, dict), "schedule must be an object")
    _require(isinstance(schedule.get("timezone"), str), "schedule.timezone must be a string")
    _require(_is_str_list(schedule.get("skip_dates", [])), "schedule.skip_dates must be a list of dates")
    windows = schedule.get("windows")
    _require(isinstance(windows, list), "schedule.windows must be a list")
    for window in windows:
        _require(isinstance(window, dict), "each window must be an object")
        days = window.get("days")
        _require(isinstance(days, list) and all(d in range(1, 8) for d in days), "window.days must be 1-7")
        for key in ("start", "end"):
            value = window.get(key)
            _require(isinstance(value, str) and len(value) == _HHMM_LEN, f"window.{key} must be HH:MM")
            try:
                dt.time.fromisoformat(value)
            except ValueError as exc:
                raise PolicyError(f"window.{key} is not a time: {value!r}") from exc
        _require(window["start"] < window["end"], "window.start must be before window.end")

    chrome = policy.get("chrome")
    _require(isinstance(chrome, dict), "chrome must be an object of Chrome policy names to values")
    for name, value in chrome.items():
        _require(isinstance(name, str) and name.isalnum(), f"bad Chrome policy name: {name!r}")
        _require(isinstance(value, (bool, int, str, list, dict)), f"bad value for Chrome policy {name}")

    processes = policy.get("processes")
    _require(isinstance(processes, dict), "processes must be an object")
    _require(processes.get("mode") in ("blocklist", "allowlist"), "processes.mode must be blocklist or allowlist")
    _require(_is_str_list(processes.get("allow", [])), "processes.allow must be a list of names")
    _require(_is_str_list(processes.get("block", [])), "processes.block must be a list of names")
    return policy


def verify_envelope(envelope, public_key_hex: str) -> dict:
    """Verify the envelope's signature and return the validated policy."""
    _require(bool(public_key_hex), "no public key configured")
    try:
        raw = base64.b64decode(envelope["payload"], validate=True)
        signature = base64.b64decode(envelope["sig"], validate=True)
        VerifyKey(bytes.fromhex(public_key_hex)).verify(raw, signature)
        policy = json.loads(raw)
    except (KeyError, TypeError, ValueError, binascii.Error, BadSignatureError) as exc:
        raise PolicyError(f"envelope rejected: {exc}") from exc
    return validate(policy)


def is_expired(policy: dict, now: dt.datetime) -> bool:
    expires = policy.get("expires_at")
    return expires is not None and dt.datetime.fromisoformat(expires) <= now


class Clock:
    """UTC clock corrected by the server's Date header, so changing the device clock has no effect."""

    def __init__(self, time_fn: Callable[[], float] = time.time):
        self._time = time_fn
        self.offset = 0.0

    def now(self) -> dt.datetime:
        return dt.datetime.fromtimestamp(self._time() + self.offset, dt.timezone.utc)

    def sync(self, http_date: str | None) -> None:
        if not http_date:
            return
        try:
            server = email.utils.parsedate_to_datetime(http_date).timestamp()
        except (TypeError, ValueError):
            return
        self.offset = server - self._time()


Fetcher = Callable[[], tuple[bytes, str | None]]


def http_fetcher(url: str, timeout: float) -> Fetcher:
    def fetch() -> tuple[bytes, str | None]:
        request = urllib.request.Request(url, headers={"User-Agent": "sq-classroom-agent"})
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (fixed https URL)
            return response.read(), response.headers.get("Date")

    return fetch


class PolicyStore:
    def __init__(self, fetcher: Fetcher, public_key_hex: str, cache_path: Path, clock: Clock):
        self._fetch = fetcher
        self._public_key = public_key_hex
        self._cache_path = cache_path
        self._clock = clock

    def _read_cache(self) -> dict | None:
        try:
            return verify_envelope(json.loads(self._cache_path.read_text()), self._public_key)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            log.warning("ignoring cached policy: %s", exc)
            return None

    def _write_cache(self, envelope: dict) -> None:
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(envelope))
        os.replace(tmp, self._cache_path)

    def load(self) -> tuple[dict, str]:
        """Return (policy, source) where source is "remote", "cache" or "default"."""
        cached = self._read_cache()
        try:
            body, date_header = self._fetch()
            self._clock.sync(date_header)
            envelope = json.loads(body)
            remote = verify_envelope(envelope, self._public_key)
        except Exception as exc:  # network errors, bad JSON, bad signature: all fall back
            log.warning("could not fetch policy: %s", exc)
        else:
            now = self._clock.now()
            if is_expired(remote, now):
                log.warning("remote policy v%s has expired", remote["version"])
            elif cached is not None and remote["version"] < cached["version"]:
                log.warning("remote policy v%s is older than cached v%s", remote["version"], cached["version"])
            else:
                self._write_cache(envelope)
                return remote, "remote"

        if cached is not None and not is_expired(cached, self._clock.now()):
            return cached, "cache"
        return DEFAULT_POLICY, "default"
