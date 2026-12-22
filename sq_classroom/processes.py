"""Closing disallowed desktop apps during class.

The agent runs as SYSTEM/root, so it only ever touches processes owned by real
(human) user accounts, never system or service processes.

``blocklist`` mode closes apps named in ``block``. ``allowlist`` mode closes every
user app not named in ``allow``, apart from the OS essentials below. ``block``
always wins over ``allow``.

The policy can give one set of rules for every OS (``{"mode": ...}``) or one per OS
(``{"windows": {...}, "macos": {...}, "linux": {...}}``).

On Windows a name alone isn't trusted, since anyone can rename a game to chrome.exe. A process
allowed by name is kept only if its program is genuine:

- Windows' own processes (ESSENTIALS): only from folders standard users can't write to.
- Chrome: from such a folder (Program Files), or signed by Google (Chrome installed for one
  user lives in that user's own folder).
- Other ``allow`` entries: from such a folder, or signed by the publisher the entry names
  ("zoom.exe@Zoom Video Communications, Inc.") for apps that install into the user's folder.
- This agent's setup file: the same file as the installed agent.

A signature alone isn't enough for Windows' own names: Microsoft also signs games.
"""

import hashlib
import logging
import os
import subprocess
import sys
from pathlib import PureWindowsPath

import psutil

from . import mac_desktop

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
    rules = processes.get(platform_key(), {"mode": "blocklist"})
    if sys.platform == "darwin" and rules.get("mode") == "desktop_allowlist":
        return {**rules, "desktop": mac_desktop.snapshot()}
    return rules


CHROME_NAMES = {"chrome.exe", "chrome_proxy.exe", "chrome_pwa_launcher.exe", "notification_helper.exe"}
AGENT_NAMES = {"sq-classroom.exe", "stayqrious-classroom-setup.exe"}


def _allow_entries(rules: dict) -> dict[str, str | None]:
    """{"chrome.exe": None, "zoom.exe": "zoom video communications, inc."} from the allow list."""
    entries = {}
    for entry in rules.get("allow", []):
        name, _, publisher = entry.partition("@")
        entries[name.strip().lower()] = publisher.strip().lower() or None
    return entries


def should_close(name: str, rules: dict, exe: str | None = None) -> bool:
    name = name.lower()
    block = {n.lower() for n in rules.get("block", [])}
    if name in block:
        return True
    if rules.get("mode") != "allowlist":
        return False
    allowed = _allow_entries(rules)
    if name not in allowed and name not in ESSENTIALS:
        return True
    return not is_genuine(name, exe, allowed.get(name))


def is_genuine(name: str, exe: str | None, publisher: str | None = None) -> bool:
    """Whether a program allowed by name really is that program (Windows; elsewhere always)."""
    if sys.platform != "win32" or not exe:
        return True  # nothing to check against (a person's own programs are always readable)
    if _protected_location(exe):
        return True
    if name in AGENT_NAMES:
        return _is_this_agent(exe)
    if publisher:
        return _signer(exe) == publisher
    if name in CHROME_NAMES:
        return _signer(exe) == "google llc"
    return False


def _protected_location(exe: str) -> bool:
    """In a folder standard users can't write to. Only these exact folders of Windows' own:
    System32 has subfolders anyone can write to (spool\\drivers\\color, Tasks)."""
    path = PureWindowsPath(exe)
    system_root = PureWindowsPath(os.environ.get("SystemRoot", r"C:\Windows"))
    if path.parent in (system_root, system_root / "System32", system_root / "SysWOW64"):
        return True
    program_data = PureWindowsPath(os.environ.get("ProgramData", r"C:\ProgramData"))
    trees = [system_root / "SystemApps", system_root / "ImmersiveControlPanel",
             program_data / "Microsoft" / "Windows Defender" / "Platform"]
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        if os.environ.get(variable):
            trees.append(PureWindowsPath(os.environ[variable]))
    return any(path.is_relative_to(tree) for tree in trees)


_signer_cache: dict[tuple, str | None] = {}
_sha_cache: dict[tuple, str | None] = {}


def _file_key(path: str) -> tuple | None:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (path.lower(), stat.st_size, stat.st_mtime_ns)


def _signer(exe: str) -> str | None:
    """The publisher a valid Authenticode signature names (lower case), cached per file version."""
    key = _file_key(exe)
    if key is None:
        return None
    if key not in _signer_cache:
        script = ("$s = Get-AuthenticodeSignature -LiteralPath $env:SQ_FILE; "
                  "if ($s.Status -eq 'Valid') { $s.SignerCertificate.GetNameInfo('SimpleName', $false) }")
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, timeout=30, env={**os.environ, "SQ_FILE": exe},
                creationflags=0x08000000,  # CREATE_NO_WINDOW
            )
            _signer_cache[key] = result.stdout.strip().lower() or None
        except (OSError, subprocess.SubprocessError):
            return None  # try again next time
    return _signer_cache[key]


def _sha256(path: str) -> str | None:
    key = _file_key(path)
    if key is None:
        return None
    if key not in _sha_cache:
        digest = hashlib.sha256()
        try:
            with open(path, "rb") as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(block)
        except OSError:
            return None
        _sha_cache[key] = digest.hexdigest()
    return _sha_cache[key]


def _is_this_agent(exe: str) -> bool:
    from .installer import installed_exe  # noqa: PLC0415 (installer imports this module)

    mine = _sha256(str(installed_exe()))
    return mine is not None and _sha256(exe) == mine


def _matches(proc, rules: dict) -> bool:
    if rules.get("mode") == "desktop_allowlist":
        return mac_desktop.disallowed(proc, rules, ESSENTIALS)
    return should_close(proc.info["name"], rules, proc.info.get("exe"))


def is_human_process(proc: psutil.Process) -> bool:
    if sys.platform == "win32":
        user = (proc.info.get("username") or "").lower()
        return bool(user) and not user.startswith(_WINDOWS_SYSTEM_PREFIXES)
    try:
        uid = proc.uids().real
        return _FIRST_HUMAN_UID <= uid < _NOBODY_UID
    except (psutil.Error, AttributeError):
        return False


def disallowed(processes: dict):
    """Yield current candidates without changing any process."""
    rules = for_platform(processes)
    me = os.getpid()
    for proc in psutil.process_iter(["pid", "name", "username", "exe"]):
        try:
            if proc.info["pid"] == me or not proc.info["name"]:
                continue
            if is_human_process(proc) and _matches(proc, rules):
                yield proc
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue


def would_close(processes: dict) -> list[str]:
    """The user processes that would be closed right now, without closing them."""
    return sorted({p.info["name"] for p in disallowed(processes)}, key=str.lower)
