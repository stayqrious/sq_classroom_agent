"""Closing disallowed desktop apps during class.

The agent runs as SYSTEM/root, so it only ever touches processes owned by real
(human) user accounts, never system or service processes.

``blocklist`` mode closes apps named in ``block``. ``allowlist`` mode closes every
user app not named in ``allow``, apart from the OS essentials below. ``block``
always wins over ``allow``.

The policy can give one set of rules for every OS (``{"mode": ...}``) or one per OS
(``{"windows": {...}, "macos": {...}, "linux": {...}}``).
"""

import logging
import os
import sys

import psutil

log = logging.getLogger(__name__)

# Never closed in allowlist mode: the desktop, sign-in, input, accessibility and printing
# processes that run as the student, and the agent itself. Chrome is not here: list it in
# the policy's "allow".
ESSENTIALS = {
    # Windows
    "explorer.exe", "dwm.exe", "ctfmon.exe", "sihost.exe", "taskhostw.exe", "runtimebroker.exe",
    "searchhost.exe", "searchapp.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
    "shellhost.exe", "textinputhost.exe", "applicationframehost.exe", "conhost.exe", "fontdrvhost.exe",
    "securityhealthsystray.exe", "lockapp.exe", "logonui.exe", "winlogon.exe", "csrss.exe", "audiodg.exe",
    "systemsettings.exe", "systemsettingsbroker.exe", "svchost.exe", "dllhost.exe", "backgroundtaskhost.exe",
    "msedgewebview2.exe", "smartscreen.exe", "credentialuibroker.exe", "splwow64.exe", "printdialog.exe",
    "osk.exe", "tabtip.exe", "narrator.exe", "magnify.exe", "defendersessionhelper.exe",
    # macOS
    "finder", "dock", "systemuiserver", "loginwindow", "windowserver", "controlcenter",
    "notificationcenter", "spotlight", "coreaudiod", "universalaccessd",
    # Linux desktops
    "systemd", "gnome-shell", "gnome-session-binary", "plasmashell", "kwin_x11", "kwin_wayland",
    "xorg", "xwayland", "pipewire", "pulseaudio", "wireplumber", "dbus-daemon", "dbus-broker",
    # The agent (its own PID is also skipped) and its setup file, so upgrades work during class
    "sq-classroom.exe", "sq-classroom", "stayqrious-classroom-setup.exe",
}

_WINDOWS_SYSTEM_PREFIXES = ("nt authority\\", "window manager\\", "font driver host\\", "nt service\\")
_FIRST_HUMAN_UID = 501 if sys.platform == "darwin" else 1000
_NOBODY_UID = 65534  # "nobody" and anything above it is not a person


def platform_key() -> str:
    return {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def for_platform(processes: dict) -> dict:
    """This OS's rules: the shared rules, or the section for this OS (none: close nothing)."""
    if "mode" in processes:
        return processes
    return processes.get(platform_key(), {"mode": "blocklist"})


def should_close(name: str, rules: dict) -> bool:
    name = name.lower()
    block = {n.lower() for n in rules.get("block", [])}
    if name in block:
        return True
    if rules.get("mode") == "allowlist":
        allow = {n.lower() for n in rules.get("allow", [])} | ESSENTIALS
        return name not in allow
    return False


def is_human_process(proc: psutil.Process) -> bool:
    if sys.platform == "win32":
        user = (proc.info.get("username") or "").lower()
        return bool(user) and not user.startswith(_WINDOWS_SYSTEM_PREFIXES)
    try:
        uid = proc.uids().real
        return _FIRST_HUMAN_UID <= uid < _NOBODY_UID
    except (psutil.Error, AttributeError):
        return False


def enforce(processes: dict, kill: bool = True) -> list[str]:
    """Close disallowed user processes. Returns the names closed, for logging."""
    rules = for_platform(processes)
    closed = []
    me = os.getpid()
    for proc in psutil.process_iter(["pid", "name", "username"]):
        try:
            if proc.info["pid"] == me or not proc.info["name"]:
                continue
            if should_close(proc.info["name"], rules) and is_human_process(proc):
                if kill:
                    proc.kill()
                closed.append(proc.info["name"])
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return closed


def would_close(processes: dict) -> list[str]:
    """The user processes that would be closed right now, without closing them."""
    return sorted(set(enforce(processes, kill=False)), key=str.lower)
