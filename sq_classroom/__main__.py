"""Command line: ``sq-classroom [install|uninstall|status|run|cleanup|configure]``.

install    install this executable as a service that starts at boot (needs admin / sudo)
uninstall  stop and remove it, along with the Chrome policy it wrote
status     print the policy in use and whether class hours are active
run        the service loop (what the installed service runs)
cleanup    remove the Chrome policy this agent wrote, without uninstalling
configure  view the optional diagnostics choice or change it with --diagnostics on|off

(update-helper is started by the agent itself to install a new version; see updater.py.)

On Windows, starting the executable with no arguments (a double-click) opens the
setup dialog instead.
"""

import argparse
import json
import logging
import logging.handlers
import sys

from pathlib import Path

from . import __version__, config, diagnostics, installer, processes, schedule, updater
from .agent import Agent
from .chrome_policy import backend_for_platform
from .policy import PolicyStore, http_fetcher
from .trusted_time import Clock

COMMANDS = ["run", "status", "cleanup", "install", "uninstall", "configure", "update-helper"]


def _setup_logging(verbose: bool, log_file: Path | None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if log_file:
        try:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            handlers.append(
                logging.handlers.RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
            )
        except OSError:
            pass
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )


def _store(clock: Clock, explicit_url: str | None = None) -> PolicyStore:
    # Native install/rollback tests use explicit local fixtures. Never share their
    # cache with the production service or relax verification for an HTTP source.
    if explicit_url and explicit_url.startswith("file:///"):
        from urllib.parse import urlsplit
        from urllib.request import url2pathname

        url = urlsplit(explicit_url)
        path = Path(url2pathname(url.path))
        if url.netloc or not path.is_absolute() or str(path).startswith(("//", "\\\\")):
            raise ValueError("Expected a local policy fixture")
        return PolicyStore(lambda: (path.read_bytes(), None), "",
                           config.data_dir() / "local-test-policy.json", clock)

    return PolicyStore(
        fetcher=http_fetcher(config.POLICY_URL, config.HTTP_TIMEOUT_SECONDS),
        public_key_hex=config.PUBLIC_KEY_HEX,
        cache_path=config.data_dir() / "policy.envelope.json",
        clock=clock,
    )


def _install_or_uninstall(args) -> int:
    def action():
        if args.command == "install":
            return installer.install(screen_notice=args.acknowledge_screen_notice, reports=args.diagnostics)
        return installer.uninstall()

    windows = sys.platform == "win32"

    if args.command == "install" and not args.gui and sys.platform != "darwin":
        print(diagnostics.NOTICE)
    if args.gui:
        installer.hide_console()
        if args.command == "uninstall" and not args.yes and not installer.confirm(
            f"Remove {installer.DISPLAY_NAME} from this PC?"
        ):
            return 1

    if windows and not installer.is_admin():
        # Ask for administrator rights (UAC) and let the elevated copy do the work and report back.
        policy_url = f' --policy-url "{args.policy_url}"' if args.policy_url else ""
        notice = " --acknowledge-screen-notice" if args.acknowledge_screen_notice else ""
        reports = f" --diagnostics {args.diagnostics}" if args.diagnostics else ""
        if installer.relaunch_elevated(f"{args.command} --gui --yes{notice}{reports}{policy_url}"):
            return 0
        message = "This needs administrator permission."
        installer.message_box(message, 0x10) if args.gui else print(f"error: {message}", file=sys.stderr)
        return 1

    if args.gui:
        return installer.gui_result(action)
    try:
        print(action())
    except installer.InstallError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _diagnostics_status() -> dict:
    return {"preference": diagnostics.choice(installer.install_dir()), "configured": bool(diagnostics.SENTRY_DSN)}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv and sys.platform == "win32" and installer.IS_COMPILED:
        return installer.windows_setup()

    parser = argparse.ArgumentParser(prog="sq-classroom", description="StayQrious classroom agent")
    parser.add_argument("command", nargs="?", default="run", choices=COMMANDS)
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--gui", action="store_true", help="report with dialog boxes (Windows)")
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    parser.add_argument("--acknowledge-screen-notice", action="store_true", help=installer.SCREEN_NOTICE)
    parser.add_argument("--diagnostics", choices=["on", "off"], help="Optional Sentry reports. "
                        "Default on for new installs. " + diagnostics.NOTICE)
    parser.add_argument("--policy-url", help="use this policy instead of the published one (for tests); "
                        "install passes it on to the service")
    parser.add_argument("--update-url", help="check this update manifest instead of the published one (tests)")
    parser.add_argument("--update-key", help="public key for --update-url's signature (tests)")
    parser.add_argument("--new", help=argparse.SUPPRESS)  # update-helper: the downloaded new version
    parser.add_argument("--new-version", help=argparse.SUPPRESS)
    parser.add_argument("--nonce", help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    if args.diagnostics and args.command not in ("configure", "install"):
        parser.error("--diagnostics is only valid for install or configure")
    if args.policy_url:
        config.POLICY_URL = args.policy_url
    if args.update_url:
        config.UPDATE_URL = args.update_url
    if args.update_key:
        config.UPDATE_PUBLIC_KEY_HEX = args.update_key
    log_file = {"run": config.data_dir() / "agent.log", "update-helper": updater.updates_dir() / "update.log"}
    _setup_logging(args.verbose, log_file.get(args.command))

    if args.command == "configure":
        if args.diagnostics:
            if not installer.is_admin() or not installer.installed_exe().is_file():
                print("Use an administrator account on an installed device.", file=sys.stderr)
                return 1
            try:
                diagnostics.save(installer.install_dir(), args.diagnostics)
            except OSError:
                print("Could not change diagnostics.", file=sys.stderr)
                return 1
        print(json.dumps(_diagnostics_status()))
        return 0

    if args.command in ("run", "update-helper") and not config.POLICY_URL.startswith("file:///"):
        logging.getLogger("sq_classroom").addHandler(diagnostics.Reports(installer.install_dir()))
    if args.command == "update-helper":
        try:
            return 0 if updater.run_helper(Path(args.new), args.new_version, args.nonce) else 1
        except Exception:
            logging.getLogger("sq_classroom.service").exception("service command failed")
            raise

    if args.command in ("install", "uninstall"):
        return _install_or_uninstall(args)

    clock = Clock(config.data_dir() / "trusted_time.json")
    chrome = backend_for_platform(config.data_dir())

    store = _store(clock, args.policy_url)
    if args.command == "cleanup":
        chrome.clear(store.load()[0]["chrome"])
        print("Chrome policy removed")
        return 0

    if args.command == "status":
        policy, source = store.load()
        now = clock.now()
        uptime = clock.uptime()
        until = (schedule.seconds_until_change(policy["schedule"], now) if now else
                 schedule.offline_remaining(policy["schedule"], uptime) or None)
        print(json.dumps({
            "source": source,
            "version": policy["version"],
            "time": now.isoformat(timespec="seconds") if now else None,
            "time_source": "policy server" if now else "unknown (no server time since the last boot)",
            "class_hours": schedule.describe(policy["schedule"], now),
            "class_hours_active": schedule.active_now(policy["schedule"], now, uptime),
            "recovery": None if now else "Connect to the internet to restore the classroom timetable.",
            "seconds_until_change": until,
            "schedule": policy["schedule"],
            "would_close_in_class": processes.would_close(policy["processes"]),
            "installed": installer.installed_exe().exists(),
            "agent_version": __version__,
            "updates": updater.status(),
            "diagnostics": _diagnostics_status(),
        }, indent=2))
        return 0

    logging.getLogger(__name__).info("sq-classroom %s starting", __version__)
    try:
        Agent(store, chrome, clock, updater=updater.Updater()).run_forever()
    except Exception:
        logging.getLogger("sq_classroom.service").exception("service command failed")
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
