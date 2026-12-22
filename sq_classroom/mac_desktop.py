"""Opt-in Mac pilot: limit the allowlist to regular apps in the console session."""

import json
import logging
import os
import subprocess

log = logging.getLogger(__name__)

# Most of these have an accessory or background activation policy. Also protect
# their system copies when they present a regular UI, e.g. during setup.
SYSTEM_INTERFACES = {
    "com.apple.finder", "com.apple.dock", "com.apple.systemuiserver",
    "com.apple.loginwindow", "com.apple.controlcenter", "com.apple.notificationcenterui",
    "com.apple.spotlight", "com.apple.systempreferences", "com.apple.voiceover",
    "com.apple.voiceoverutility", "com.apple.accessibilitykeyboard",
    "com.apple.universalaccesscontrol", "com.apple.keyboardviewer",
    "com.apple.printcenter", "com.apple.print.printcenter", "com.apple.securityagent",
    "com.apple.usernotificationcenter", "com.apple.coreauthui",
}

# No Apple Events or UI scripting. Use the read-only running applications list.
_LIST_APPS = """
ObjC.import('AppKit')
const apps = $.NSWorkspace.sharedWorkspace.runningApplications
const result = []
for (let i = 0; i < apps.count; i++) {
    const app = apps.objectAtIndex(i)
    if (app.activationPolicy === 0 && app.bundleIdentifier && app.executableURL) {
        result.push([app.processIdentifier, ObjC.unwrap(app.bundleIdentifier),
                     ObjC.unwrap(app.executableURL.path)])
    }
}
JSON.stringify(result)
"""


def snapshot():
    """Return console UID and regular applications indexed by PID, or no candidates."""
    try:
        uid = os.stat("/dev/console").st_uid
        if uid < 501:
            return None, {}
        command = ["/usr/bin/osascript", "-l", "JavaScript", "-e", _LIST_APPS]
        if os.geteuid() == 0:
            command = ["/bin/launchctl", "asuser", str(uid), "/usr/bin/sudo", "-n", "-u", f"#{uid}",
                       *command]
        elif os.geteuid() != uid:
            return None, {}
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=3)
        rows = json.loads(result.stdout)
        apps = {pid: (bundle.lower(), path) for pid, bundle, path in rows
                if type(pid) is int and isinstance(bundle, str) and bundle
                and isinstance(path, str) and path.startswith("/")}
        return uid, apps
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        log.warning("Mac desktop inventory unavailable. Skipping app closure this cycle.")
        return None, {}


def disallowed(proc, rules, essentials):
    uid, apps = rules["desktop"]
    candidate = apps.get(proc.info["pid"])
    if not candidate or uid is None or proc.uids().real != uid:
        return False
    bundle, path = candidate
    if proc.info.get("exe") != path:
        return False
    if path.startswith("/System/") and (
        bundle in SYSTEM_INTERFACES or proc.info["name"].lower() in essentials
    ):
        return False
    return bundle not in {name.lower() for name in rules["allow"]}
