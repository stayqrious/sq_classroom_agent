"""Give students time to save work before enforcing application rules."""

import logging
import os
import subprocess
import sys
from pathlib import Path

import psutil

from . import processes

log = logging.getLogger(__name__)
SAVE_SECONDS = 20
QUIT_SECONDS = 15
NOTICE = (f"Class has started. Save your work now. In {SAVE_SECONDS} seconds StayQrious will ask "
          f"non-class apps to quit. They may be forced to close {QUIT_SECONDS} seconds later.")


def _windows_tool(name):
    return str(Path(os.environ["SystemRoot"]) / "System32" / name)


def _mac_script(script):
    # A LaunchDaemon has no desktop. Run only the fixed script as the console user.
    uid = os.stat("/dev/console").st_uid
    if uid < 501:
        return
    subprocess.run(["/bin/launchctl", "asuser", str(uid), "/usr/bin/sudo", "-n", "-u", f"#{uid}",
                    "/usr/bin/osascript", "-l", "JavaScript", "-e", script],
                   timeout=3, capture_output=True, check=True)


def notify(message=NOTICE):
    if sys.platform == "win32":
        subprocess.run([_windows_tool("msg.exe"), "*", f"/TIME:{SAVE_SECONDS}", message],
                       timeout=3, capture_output=True, check=True)
    elif sys.platform == "darwin":
        _mac_script('const app = Application.currentApplication(); app.includeStandardAdditions = true; '
                    f'app.displayNotification("{message}", {{withTitle:"StayQrious Classroom"}})')


def request_quit(proc):
    if sys.platform == "win32":
        # Without /F, taskkill requests a normal window close. Services may not
        # have access to the desktop. psutil.terminate() would force-kill here.
        subprocess.run([_windows_tool("taskkill.exe"), "/PID", str(proc.pid)],
                       timeout=3, capture_output=True, check=True)
    elif sys.platform == "darwin":
        if proc.uids().real == os.stat("/dev/console").st_uid:
            _mac_script('ObjC.import("AppKit"); '
                        f'$.NSRunningApplication.runningApplicationWithProcessIdentifier({proc.pid}).terminate')
    else:
        proc.terminate()


class ClassStart:
    """One warning per class. Re-evaluate eligibility on every tick, including before force."""

    def __init__(self, monotonic):
        self.monotonic = monotonic
        self.warned = False
        self.reset()

    def approaching(self, seconds):
        if seconds is None or seconds > 120:
            self.warned = False
        elif not self.warned:
            self.warned = True
            try:
                notify("Class starts within two minutes. Please save your work and close non-class apps.")
            except (OSError, subprocess.SubprocessError):
                log.warning("Could not display the pre-class reminder")

    def reset(self):
        self.start = None
        self.pending = {}

    def __call__(self, rules):
        now = self.monotonic()
        if self.start is None:
            self.warned = False
            self.start = now
            try:
                notify()
            except (OSError, subprocess.SubprocessError):
                log.warning("Could not display the class start notice")
        if now - self.start < SAVE_SECONDS:
            return []

        closed = []
        pending = {}
        # Bound slow platform calls per tick so Chrome and the schedule still refresh.
        attempts = 0
        for proc in processes.disallowed(rules):
            try:
                if not proc.is_running():
                    continue
                identity = proc.pid, proc.create_time(), proc.info["name"]
                deadline = self.pending.get(identity)
                if deadline is None:
                    if attempts >= 4:
                        continue
                    attempts += 1
                    try:
                        request_quit(proc)
                    except (OSError, subprocess.SubprocessError):
                        log.debug("Normal close unavailable for %s", proc.info["name"])
                    pending[identity] = self.monotonic() + QUIT_SECONDS
                elif now < deadline:
                    pending[identity] = deadline
                else:
                    proc.kill()
                    closed.append(proc.info["name"])
            except psutil.Error:
                continue
        self.pending = pending
        return closed
