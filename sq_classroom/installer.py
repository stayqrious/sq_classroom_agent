"""Self-installer: the built executable installs and uninstalls itself.

Windows  Double-click sq-classroom.exe, or run ``sq-classroom.exe install``. It asks for
         administrator rights (UAC), copies itself to Program Files, registers a SYSTEM
         scheduled task that starts at boot and restarts on failure, starts it, and adds an
         entry to Settings > Apps so it can be uninstalled like any other program.
macOS    ``sudo ./sq-classroom install``: copies itself to /Library and registers a LaunchDaemon.
Linux    ``sudo ./sq-classroom install``: copies itself to /opt and registers a systemd service.

Running ``install`` again over an existing install upgrades it in place. ``uninstall`` stops
the agent, removes the Chrome policy it wrote, and deletes its files.
"""

import json
import logging
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from xml.sax.saxutils import escape

import psutil

from . import __version__, config, diagnostics, schedule, screen_permission
from .chrome_policy import backend_for_platform

IS_COMPILED = "__compiled__" in globals()  # set by Nuitka in compiled modules

DISPLAY_NAME = "StayQrious Classroom"
TASK_NAME = "StayQrious Classroom Agent"
UNINSTALL_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\StayQriousClassroom"
MAC_LABEL = "com.stayqrious.classroom"
MAC_PLIST = Path(f"/Library/LaunchDaemons/{MAC_LABEL}.plist")
LINUX_UNIT = Path("/etc/systemd/system/sq-classroom.service")


class InstallError(RuntimeError):
    pass


# --- Locations ---------------------------------------------------------------------------------


def install_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "StayQrious" / "Classroom"
    if sys.platform == "darwin":
        return Path("/Library/StayQrious/Classroom")
    return Path("/opt/sq-classroom")


def installed_exe() -> Path:
    return install_dir() / ("sq-classroom.exe" if sys.platform == "win32" else "sq-classroom")


def current_exe() -> Path:
    """Path of the executable the user launched (for Nuitka onefile, the onefile binary itself)."""
    compiled = globals().get("__compiled__")
    original = getattr(compiled, "original_argv0", None)
    return Path(original or sys.argv[0]).resolve()


def _same_path(a: Path, b: Path) -> bool:
    if sys.platform == "win32":
        return os.path.normcase(str(a)) == os.path.normcase(str(b))
    return a == b


def is_installed_copy() -> bool:
    return _same_path(current_exe(), installed_exe())


# --- Service definitions -----------------------------------------------------------------------


def service_arguments() -> list[str]:
    """What the service runs: ``run``, plus any policy or update source install was given (CI)."""
    arguments = ["run"]
    if config.POLICY_URL != config.DEFAULT_POLICY_URL:
        arguments += ["--policy-url", config.POLICY_URL]
    if config.UPDATE_URL != config.DEFAULT_UPDATE_URL:
        arguments += ["--update-url", config.UPDATE_URL]
    if config.UPDATE_PUBLIC_KEY_HEX != config.DEFAULT_UPDATE_PUBLIC_KEY_HEX:
        arguments += ["--update-key", config.UPDATE_PUBLIC_KEY_HEX]
    return arguments


def windows_task_xml(exe: Path) -> str:
    """Task Scheduler definition: SYSTEM, at boot, never times out, and started again if it stops.

    "Restart on failure" only covers a failed start, not a process ended from Task Manager, so a
    second trigger fires every minute. Only one copy may run (IgnoreNew), so while the agent is
    running that trigger does nothing; after it is killed, the next one starts it again.
    """
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>StayQrious classroom agent: class-hours lockdown for Chrome and apps.</Description>
  </RegistrationInfo>
  <Triggers>
    <BootTrigger><Enabled>true</Enabled></BootTrigger>
    <TimeTrigger>
      <StartBoundary>2020-01-01T00:00:00</StartBoundary>
      <Repetition><Interval>PT1M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure><Interval>PT1M</Interval><Count>999</Count></RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(exe))}</Command>
      <Arguments>{escape(subprocess.list2cmdline(service_arguments()))}</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def mac_plist(exe: Path) -> str:
    log = config.data_dir() / "stderr.log"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{MAC_LABEL}</string>
  <key>ProgramArguments</key>
  <array>{"".join(f"<string>{escape(a)}</string>" for a in [str(exe), *service_arguments()])}</array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardErrorPath</key><string>{escape(str(log))}</string>
</dict>
</plist>
"""


def linux_unit(exe: Path) -> str:
    return f"""[Unit]
Description=StayQrious classroom agent
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
ExecStart={" ".join(shlex.quote(a).replace("%", "%%") for a in [str(exe), *service_arguments()])}
Restart=always
RestartSec=5
User=root
StateDirectory=sq-classroom

[Install]
WantedBy=multi-user.target
"""


# --- Helpers -----------------------------------------------------------------------------------


def _run(args, check=True):
    result = subprocess.run(args, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise InstallError(f"{' '.join(map(str, args))} failed: {(result.stderr or result.stdout).strip()}")
    return result


def is_admin() -> bool:
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415

        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except OSError:
            return False
    return os.geteuid() == 0


def _stop_running_copies() -> None:
    """Kill running copies of the installed executable (and their children), except this process."""
    target = installed_exe()
    # Never this process or its own parents: with a onefile build our parent is the launcher,
    # and when uninstalling from the installed copy that launcher *is* the installed exe.
    spared = {os.getpid()} | {parent.pid for parent in psutil.Process().parents()}
    for proc in psutil.process_iter(["pid", "exe"]):
        try:
            if proc.info["pid"] in spared or not proc.info["exe"] or not _same_path(Path(proc.info["exe"]), target):
                continue
            for child in proc.children(recursive=True):
                if child.pid not in spared:
                    child.kill()
            proc.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    time.sleep(1)  # let Windows release the file


def _copy_self() -> Path:
    source, target = current_exe(), installed_exe()
    target.parent.mkdir(parents=True, exist_ok=True)
    if not _same_path(source, target):
        tmp = target.with_name(target.name + ".new")
        shutil.copy2(source, tmp)
        os.replace(tmp, target)
    os.chmod(target, 0o755)
    return target


def _remove_install_dir() -> None:
    shutil.rmtree(install_dir(), ignore_errors=True)
    try:
        install_dir().parent.rmdir()  # e.g. "StayQrious", only if nothing else is in it
    except OSError:
        pass


# --- Windows -----------------------------------------------------------------------------------


def _clear_chrome_policy() -> None:
    """Remove the Chrome policy the agent wrote, including any it lost track of.

    Uses the cached policy and the built-in one to recognise leftovers (see
    OwnedKeysBackend._left_behind), so an agent that stopped mid-class leaves nothing behind.
    """
    from .default_policy import DEFAULT_POLICY  # noqa: PLC0415
    from .policy import parse_policy  # noqa: PLC0415

    known = [DEFAULT_POLICY["chrome"]]
    try:
        cached = json.loads((config.data_dir() / "policy.envelope.json").read_text())
        known.insert(0, parse_policy(cached, config.PUBLIC_KEY_HEX)["chrome"])
    except (OSError, ValueError):
        pass
    backend = backend_for_platform(config.data_dir())
    for chrome in known:
        backend.clear(chrome)


def _windows_install() -> None:
    # Remove the old task first: its every-minute trigger could start the old copy mid-upgrade.
    _run(["schtasks", "/End", "/TN", TASK_NAME], check=False)
    _run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], check=False)
    _stop_running_copies()
    exe = _copy_self()
    # Only Administrators and SYSTEM may change the install and data folders; Users may read.
    # (ProgramData otherwise lets standard users create files, e.g. a cached policy they own.)
    data = config.data_dir()
    _clear_chrome_policy()  # before the data folder (and its record of what was written) goes
    shutil.rmtree(data, ignore_errors=True)  # start clean so no user-owned file survives
    data.mkdir(parents=True, exist_ok=True)
    for folder in (exe.parent, data):
        _run(["icacls", str(folder), "/inheritance:r", "/grant:r",
              "*S-1-5-32-544:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-545:(OI)(CI)RX"])

    with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-16") as handle:
        handle.write(windows_task_xml(exe))
    try:
        _run(["schtasks", "/Create", "/TN", TASK_NAME, "/XML", handle.name, "/F"])
    finally:
        os.unlink(handle.name)
    _run(["schtasks", "/Run", "/TN", TASK_NAME])
    _windows_register_uninstall_entry(exe)


def _windows_register_uninstall_entry(exe: Path) -> None:
    import winreg  # noqa: PLC0415

    values = {
        "DisplayName": DISPLAY_NAME,
        "DisplayVersion": __version__,
        "Publisher": "StayQrious",
        "DisplayIcon": str(exe),
        "InstallLocation": str(exe.parent),
        "UninstallString": f'"{exe}" uninstall --gui',
        "QuietUninstallString": f'"{exe}" uninstall',
    }
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, UNINSTALL_KEY, 0,
                            winreg.KEY_WRITE | winreg.KEY_WOW64_64KEY) as key:
        for name, value in values.items():
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)


def _windows_uninstall() -> None:
    import winreg  # noqa: PLC0415

    _run(["schtasks", "/End", "/TN", TASK_NAME], check=False)
    _run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], check=False)
    _stop_running_copies()
    _clear_chrome_policy()
    try:
        winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, UNINSTALL_KEY, winreg.KEY_WOW64_64KEY, 0)
    except FileNotFoundError:
        pass
    shutil.rmtree(config.data_dir(), ignore_errors=True)
    if is_installed_copy():
        _windows_delete_folder_after_exit(install_dir())
    else:
        _remove_install_dir()


def _windows_start_detached(command_line: str) -> None:
    """Start a hidden process through WMI, so it runs outside the onefile launcher's job object
    (which kills every process it started when it exits) and outlives the agent's own task."""
    command = command_line.replace("'", "''")
    script = (
        f"$a = @{{CommandLine='{command}'; CurrentDirectory=$env:SystemRoot}}; "
        "try { $a.ProcessStartupInformation = New-CimInstance -ClassName Win32_ProcessStartup "
        "-Namespace root/cimv2 -ClientOnly -Property @{ShowWindow=[UInt16]0} } catch {}; "
        "Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments $a | Out-Null"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        creationflags=0x08000000,  # CREATE_NO_WINDOW
    )


def start_detached(arguments: list[str]) -> None:
    """Start a process that keeps running when the agent and its service are stopped."""
    if sys.platform == "win32":
        _windows_start_detached(subprocess.list2cmdline(arguments))
        return
    # A new session leaves launchd's (or systemd's) process group, which is killed with the agent.
    subprocess.Popen(arguments, start_new_session=True, close_fds=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _windows_delete_folder_after_exit(folder: Path) -> None:
    """A running .exe cannot delete itself, so remove its folder a few seconds after we exit.

    Deletion at the next reboot is registered as well, in case the helper cannot run.
    """
    import ctypes  # noqa: PLC0415

    _windows_start_detached(f'cmd /c ping -n 5 127.0.0.1 >nul & rmdir /s /q "{folder}" & rmdir "{folder.parent}"')
    delay_until_reboot = 0x4  # MOVEFILE_DELAY_UNTIL_REBOOT
    for path in [*sorted(folder.rglob("*"), reverse=True), folder]:  # files first, then folders
        ctypes.windll.kernel32.MoveFileExW(str(path), None, delay_until_reboot)


# --- macOS and Linux ---------------------------------------------------------------------------


def _mac_install() -> None:
    _run(["launchctl", "bootout", f"system/{MAC_LABEL}"], check=False)
    _stop_running_copies()
    exe = _copy_self()
    config.data_dir().mkdir(parents=True, exist_ok=True)
    MAC_PLIST.write_text(mac_plist(exe))
    os.chmod(MAC_PLIST, 0o644)
    _run(["launchctl", "bootstrap", "system", str(MAC_PLIST)])


def _mac_uninstall() -> None:
    _run(["launchctl", "bootout", f"system/{MAC_LABEL}"], check=False)
    _stop_running_copies()
    _clear_chrome_policy()
    MAC_PLIST.unlink(missing_ok=True)
    shutil.rmtree(config.data_dir(), ignore_errors=True)
    _remove_install_dir()


def _linux_install() -> None:
    _run(["systemctl", "stop", "sq-classroom.service"], check=False)
    _stop_running_copies()
    exe = _copy_self()
    LINUX_UNIT.write_text(linux_unit(exe))
    os.chmod(LINUX_UNIT, 0o644)
    _run(["systemctl", "daemon-reload"])
    _run(["systemctl", "enable", "--now", "sq-classroom.service"])


def _linux_uninstall() -> None:
    _run(["systemctl", "disable", "--now", "sq-classroom.service"], check=False)
    _stop_running_copies()
    _clear_chrome_policy()
    LINUX_UNIT.unlink(missing_ok=True)
    _run(["systemctl", "daemon-reload"], check=False)
    shutil.rmtree(config.data_dir(), ignore_errors=True)
    _remove_install_dir()


# --- Entry points ------------------------------------------------------------------------------


def _updating() -> bool:
    # Only the existing admin-owned updater runs its new binary (or rollback
    # helper) from this directory. Updates cannot grant privacy permissions.
    return (current_exe().parent == install_dir() / "updates"
            and installed_exe().is_file() and (install_dir() / "updates/expect").is_file())


def install(*, screen_notice: bool = False, reports: str | None = None) -> str:
    if not IS_COMPILED:
        raise InstallError("install works from the built executable; see the README to build it")
    if not is_admin():
        raise InstallError("administrator rights are needed (on macOS and Linux, run with sudo)")
    # Local file policies are the isolated install/rollback tests, with no enrollment.
    fixture = config.POLICY_URL.startswith("file:///")
    updating = _updating()
    if not fixture and not updating:
        reports = reports or diagnostics.choice(install_dir(), default="on")
        if sys.platform == "darwin":
            try:
                reports = screen_permission.require_mac_permission(install_dir(), reports)
            except screen_permission.PermissionSetupError as exc:
                raise InstallError(str(exc)) from exc
        if sys.platform == "win32" and not screen_notice:
            raise InstallError(f"{SCREEN_NOTICE}\nRead the notice and pass --acknowledge-screen-notice to proceed.")
        try:
            diagnostics.save(install_dir(), reports)
        except OSError as exc:
            raise InstallError("Could not save the diagnostics choice.") from exc
    try:
        {"win32": _windows_install, "darwin": _mac_install}.get(sys.platform, _linux_install)()
    except Exception:
        # Only after a completed choice. Never submit cancellations or a failed permission check.
        if not fixture and not updating and reports == "on":
            handler = diagnostics.Reports(install_dir())
            try:
                handler.emit(logging.LogRecord("sq_classroom.installer", logging.ERROR, "", 0,
                                               "installation failed", (), None))
            finally:
                handler.close()
        raise
    return (f"{DISPLAY_NAME} {__version__} is installed and running from {install_dir()}.\n\n"
            f"Class hours now: {class_hours()}. They follow the online policy, so changes there apply "
            "without reinstalling.")


def uninstall() -> str:
    if not is_admin():
        raise InstallError("administrator rights are needed (on macOS and Linux, run with sudo)")
    {"win32": _windows_uninstall, "darwin": _mac_uninstall}.get(sys.platform, _linux_uninstall)()
    return f"{DISPLAY_NAME} has been removed, along with its Chrome policy."


def class_hours() -> str:
    """The class hours in the published policy, or in the built-in one if it can't be downloaded."""
    from .default_policy import DEFAULT_POLICY  # noqa: PLC0415
    from .policy import http_fetcher, parse_policy  # noqa: PLC0415

    try:
        body, _ = http_fetcher(config.POLICY_URL, config.HTTP_TIMEOUT_SECONDS)()
        return schedule.describe(parse_policy(json.loads(body), config.PUBLIC_KEY_HEX)["schedule"])
    except (OSError, ValueError):  # offline, or a bad file: the agent would also use its fallback
        return schedule.describe(DEFAULT_POLICY["schedule"])


# --- Windows double-click experience -----------------------------------------------------------


_SHELLS = {"cmd.exe", "powershell.exe", "pwsh.exe", "bash.exe", "sh.exe", "windowsterminal.exe", "wsl.exe"}
SCREEN_NOTICE = (
    "The school plans to require remote screenshots of the student's screen during class. "
    "Screenshots could include private windows. This version does not capture or send images or audio. "
    "Acknowledging this notice does not grant Windows capture permission or authorize uploads."
)


def started_from_shell() -> bool:
    """True when a terminal launched us (so the console window is the user's, not ours)."""
    try:
        proc = psutil.Process()
        own_name = proc.name().lower()
        for parent in proc.parents()[:4]:
            name = parent.name().lower()
            if name == own_name:  # Nuitka's onefile bootstrap is our parent; look past it
                continue
            return name in _SHELLS
    except psutil.Error:
        pass
    return False


def hide_console() -> None:
    """Hide the console window Windows opens for a double-clicked console program."""
    if sys.platform != "win32" or started_from_shell():
        return
    import ctypes  # noqa: PLC0415

    window = ctypes.windll.kernel32.GetConsoleWindow()
    if window:
        ctypes.windll.user32.ShowWindow(window, 0)  # SW_HIDE


def message_box(text: str, flags: int = 0x40) -> int:
    import ctypes  # noqa: PLC0415

    return ctypes.windll.user32.MessageBoxW(None, text, DISPLAY_NAME, flags | 0x10000)  # MB_SETFOREGROUND


def confirm(text: str) -> bool:
    return message_box(text, 0x04 | 0x20) == 6  # MB_YESNO | MB_ICONQUESTION; 6 = IDYES


def relaunch_elevated(arguments: str) -> bool:
    """Start this executable again with a UAC prompt. Returns False if the user declined."""
    import ctypes  # noqa: PLC0415

    return ctypes.windll.shell32.ShellExecuteW(None, "runas", str(current_exe()), arguments, None, 1) > 32


def windows_setup() -> int:
    """What a double-click does: offer to install (or say it is installed), with message boxes."""
    hide_console()
    if is_installed_copy():
        message_box(f"{DISPLAY_NAME} is installed and runs automatically.\n\n"
                    f"Class hours: {class_hours()}.\n\n"
                    "To remove it, open Settings > Apps > Installed apps.")
        return 0
    if not confirm(
        "Privacy and system changes\n\n"
        "This installs a SYSTEM task at startup for all accounts, including parents. "
        "It changes Chrome settings during class and can force apps to close. "
        "After an offline restart, restrictions can continue until the time is verified.\n\n"
        "The agent checks running apps locally and logs closed app names. "
        "It requests the schedule from Cloudflare Pages and downloads releases from GitHub. "
        "These services see your IP address. No browsing history or app list is uploaded.\n\n"
        "https://github.com/stayqrious/sq_classroom_agent/blob/main/PRIVACY.md\n\n"
        "Continue to check class hours and review installation?"
    ):
        return 1
    if not confirm(f"{SCREEN_NOTICE}\n\nDo you acknowledge this notice and want to continue setup?"):
        return 1
    # Yes / No / Cancel. Keep an existing opt-out selected on reinstall.
    previous = diagnostics.choice(install_dir(), default="on")
    answer = message_box(diagnostics.NOTICE, 0x03 | 0x20 | (0x100 if previous == "off" else 0))
    if answer not in (6, 7):
        return 1
    reports = "on" if answer == 6 else "off"
    if not confirm(f"Install {DISPLAY_NAME} on this PC?\n\nDuring class hours ({class_hours()}) "
                   "Chrome will open only school websites and non-class apps will be closed. "
                   "Save work before class. Release builds install verified updates automatically "
                   "outside class hours. You can remove the agent in Settings > Apps."):
        return 1
    if not is_admin():
        if not relaunch_elevated(f"install --gui --acknowledge-screen-notice --diagnostics {reports}"):
            message_box("Installation needs administrator permission.", 0x10)
            return 1
        return 0
    return gui_result(lambda: install(screen_notice=True, reports=reports))


def gui_result(action) -> int:
    try:
        message = action()
    except Exception as exc:  # show any failure to the parent instead of a vanished window
        message_box(f"Something went wrong:\n\n{exc}", 0x10)
        return 1
    message_box(message)
    return 0
