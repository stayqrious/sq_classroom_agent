"""Closing disallowed desktop apps during class.

The agent runs as SYSTEM/root, so it only ever touches processes owned by real
(human) user accounts, never system or service processes.

``blocklist`` mode closes apps named in ``block``. ``allowlist`` mode closes every
user app not named in ``allow``, apart from the OS essentials below. ``block``
always wins over ``allow``.
"""

import logging
import os
import sys

import psutil

log = logging.getLogger(__name__)

# Never closed in allowlist mode: shells, desktop and session processes, and the agent itself.
ESSENTIALS = {
    # Windows
    "explorer.exe", "dwm.exe", "ctfmon.exe", "sihost.exe", "taskhostw.exe", "runtimebroker.exe",
    "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe", "textinputhost.exe",
    "applicationframehost.exe", "conhost.exe", "fontdrvhost.exe", "securityhealthsystray.exe",
    "lockapp.exe", "logonui.exe", "winlogon.exe", "csrss.exe", "audiodg.exe", "systemsettings.exe",
    # macOS
    "finder", "dock", "systemuiserver", "loginwindow", "windowserver", "controlcenter",
    "notificationcenter", "spotlight", "coreaudiod", "universalaccessd",
    # Linux desktops
    "systemd", "gnome-shell", "gnome-session-binary", "plasmashell", "kwin_x11", "kwin_wayland",
    "xorg", "xwayland", "pipewire", "pulseaudio", "wireplumber", "dbus-daemon", "dbus-broker",
    # Chrome itself
    "chrome.exe", "google chrome", "google chrome helper", "google chrome helper (renderer)",
    "google chrome helper (gpu)", "google chrome helper (plugin)", "chrome", "google-chrome",
    "chrome_crashpad_handler",
    # The agent (its own PID is also skipped)
    "sq-classroom.exe", "sq-classroom",
}

_WINDOWS_SYSTEM_PREFIXES = ("nt authority\\", "window manager\\", "font driver host\\", "nt service\\")
_FIRST_HUMAN_UID = 501 if sys.platform == "darwin" else 1000
_NOBODY_UID = 65534  # "nobody" and anything above it is not a person


def should_close(name: str, processes: dict) -> bool:
    name = name.lower()
    block = {n.lower() for n in processes.get("block", [])}
    if name in block:
        return True
    if processes.get("mode") == "allowlist":
        allow = {n.lower() for n in processes.get("allow", [])} | ESSENTIALS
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


def enforce(processes: dict) -> list[str]:
    """Close disallowed user processes. Returns the names closed, for logging."""
    closed = []
    me = os.getpid()
    for proc in psutil.process_iter(["pid", "name", "username"]):
        try:
            if proc.info["pid"] == me or not proc.info["name"]:
                continue
            if should_close(proc.info["name"], processes) and is_human_process(proc):
                proc.kill()
                closed.append(proc.info["name"])
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return closed
