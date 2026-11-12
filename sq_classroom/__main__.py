"""Command line: ``sq-classroom [run|status|cleanup]``.

run      the service loop (what the installer registers to start at boot)
status   print the policy in use and whether class hours are active
cleanup  remove the Chrome policy this agent wrote (the uninstaller runs this)
"""

import argparse
import json
import logging
import logging.handlers
import sys

from . import __version__, config, schedule
from .agent import Agent
from .chrome_policy import backend_for_platform
from .policy import Clock, PolicyStore, http_fetcher


def _setup_logging(verbose: bool) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    try:
        config.data_dir().mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                config.data_dir() / "agent.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
            )
        )
    except OSError:
        pass  # not running as admin (e.g. `status`): log to stderr only
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )


def _store(clock: Clock) -> PolicyStore:
    return PolicyStore(
        fetcher=http_fetcher(config.POLICY_URL, config.HTTP_TIMEOUT_SECONDS),
        public_key_hex=config.PUBLIC_KEY_HEX,
        cache_path=config.data_dir() / "policy.envelope.json",
        clock=clock,
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="sq-classroom", description="StayQrious classroom agent")
    parser.add_argument("command", nargs="?", default="run", choices=["run", "status", "cleanup"])
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)

    clock = Clock()
    chrome = backend_for_platform(config.data_dir())

    if args.command == "cleanup":
        chrome.clear()
        print("Chrome policy removed")
        return 0

    store = _store(clock)
    if args.command == "status":
        policy, source = store.load()
        now = clock.now()
        until = schedule.seconds_until_change(policy["schedule"], now)
        print(json.dumps({
            "source": source,
            "version": policy["version"],
            "class_hours_active": schedule.is_active(policy["schedule"], now),
            "seconds_until_change": until,
            "schedule": policy["schedule"],
        }, indent=2))
        return 0

    logging.getLogger(__name__).info("sq-classroom %s starting", __version__)
    Agent(store, chrome, clock).run_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
