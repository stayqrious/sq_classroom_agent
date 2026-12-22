"""Fetching, validating and caching the class policy.

Release builds check the pinned signature on the signed Cloudflare feed and
cached document. Development builds can also consume the legacy plain feed.

Order of preference: fresh remote policy, then the last good cached policy, then
the built-in default. A remote policy older than the cached one (an old copy
served again) is rejected, and so is any policy past its ``expires_at``.
"""

import base64
import binascii
import datetime as dt
import json
import logging
import os
import secrets
import urllib.request
from collections.abc import Callable
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

from .default_policy import DEFAULT_POLICY
from .trusted_time import Clock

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
    try:
        ZoneInfo(schedule["timezone"])
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise PolicyError("schedule.timezone must be a known IANA time zone") from exc
    _require(_is_str_list(schedule.get("skip_dates", [])), "schedule.skip_dates must be a list of dates")
    windows = schedule.get("windows")
    _require(isinstance(windows, list), "schedule.windows must be a list")
    _require(schedule.get("when_time_unknown", "restrict") in ("restrict", "allow"),
             "schedule.when_time_unknown must be restrict or allow")
    if "offline_limit_minutes" in schedule:
        limit = schedule["offline_limit_minutes"]
        _require(type(limit) is int and 1 <= limit <= 1440,
                 "schedule.offline_limit_minutes must be an integer between 1 and 1440")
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
    if "mode" in processes:
        _validate_process_rules(processes, "processes")
    else:
        _require(bool(processes) and set(processes) <= _PLATFORMS,
                 "processes must have a mode, or windows / macos / linux sections")
        for platform, rules in processes.items():
            _validate_process_rules(rules, f"processes.{platform}")
    return policy


_PLATFORMS = {"windows", "macos", "linux"}


def _validate_process_rules(rules, where: str) -> None:
    _require(isinstance(rules, dict), f"{where} must be an object")
    if rules.get("mode") == "desktop_allowlist":
        _require(where == "processes.macos", "desktop_allowlist is for macOS only")
        allow = rules.get("allow")
        _require(_is_str_list(allow) and "com.google.chrome" in [item.lower() for item in allow],
                 "the Mac pilot requires com.google.Chrome in allow")
        _require(rules.get("block", []) == [], "remove process blocks for the Mac pilot")
        return
    _require(rules.get("mode") in ("blocklist", "allowlist"), f"{where}.mode must be blocklist or allowlist")
    _require(_is_str_list(rules.get("allow", [])), f"{where}.allow must be a list of names")
    _require(_is_str_list(rules.get("block", [])), f"{where}.block must be a list of names")


def verify_signed(envelope, public_key_hex: str):
    """Check a signed envelope ({"payload": base64, "sig": base64}) and return its JSON payload."""
    _require(bool(public_key_hex), "no public key configured")
    try:
        raw = base64.b64decode(envelope["payload"], validate=True)
        signature = base64.b64decode(envelope["sig"], validate=True)
        VerifyKey(bytes.fromhex(public_key_hex)).verify(raw, signature)
        return json.loads(raw)
    except (KeyError, TypeError, ValueError, binascii.Error, BadSignatureError) as exc:
        raise PolicyError(f"envelope rejected: {exc}") from exc


def verify_envelope(envelope, public_key_hex: str) -> dict:
    """Verify the envelope's signature and return the validated policy."""
    return validate(verify_signed(envelope, public_key_hex))


def parse_policy(document, public_key_hex: str) -> dict:
    """Return the validated policy from a fetched or cached document (plain or signed)."""
    if isinstance(document, dict) and "payload" in document and "sig" in document:
        return verify_envelope(document, public_key_hex)
    _require(not public_key_hex, "this build only accepts signed policies")
    return validate(document)


def is_expired(policy: dict, now: dt.datetime | None) -> bool:
    """True once ``expires_at`` has passed. While the time is unknown (None), nothing expires."""
    expires = policy.get("expires_at")
    return expires is not None and now is not None and dt.datetime.fromisoformat(expires) <= now


Fetcher = Callable[[], tuple[bytes, str | None]]


NO_CACHE_HEADERS = {
    "User-Agent": "sq-classroom-agent",
    "Cache-Control": "no-cache",  # ask every cache on the way to fetch a fresh copy
    "Pragma": "no-cache",  # the same, for old HTTP/1.0 proxies
}


def cache_busted(url: str, token: str) -> str:
    """Add a changing query parameter, so even a proxy that ignores the headers misses its cache."""
    if not url.startswith(("https://", "http://")):
        return url  # a local file (tests) has no cache, and a query would break its path
    return f"{url}{'&' if '?' in url else '?'}t={token}"


def http_fetcher(url: str, timeout: float) -> Fetcher:
    def fetch() -> tuple[bytes, str | None]:
        request = urllib.request.Request(cache_busted(url, secrets.token_hex(6)), headers=NO_CACHE_HEADERS)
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
            return parse_policy(json.loads(self._cache_path.read_text()), self._public_key)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            log.warning("ignoring cached policy: %s", exc)
            return None

    def _write_cache(self, document) -> None:
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(document))
        os.replace(tmp, self._cache_path)

    def load(self) -> tuple[dict, str]:
        """Return (policy, source) where source is "remote", "cache" or "default"."""
        cached = self._read_cache()
        try:
            body, date_header = self._fetch()
            document = json.loads(body)
            remote = parse_policy(document, self._public_key)
            self._clock.sync(date_header)
        except Exception as exc:  # network errors, bad JSON, invalid policy, bad signature: all fall back
            log.warning("could not fetch policy: %s", exc)
        else:
            now = self._clock.now()
            if is_expired(remote, now):
                log.warning("remote policy v%s has expired", remote["version"])
            elif cached is not None and remote["version"] < cached["version"]:
                log.warning("remote policy v%s is older than cached v%s", remote["version"], cached["version"])
            else:
                self._write_cache(document)
                return remote, "remote"

        if cached is not None and not is_expired(cached, self._clock.now()):
            return cached, "cache"
        return DEFAULT_POLICY, "default"
