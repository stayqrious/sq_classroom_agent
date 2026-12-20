"""Interactive Mac enrollment only. Never capture a frame or run in the daemon."""

import os
import subprocess
import tempfile
from pathlib import Path

APP_NAME = "StayQrious Classroom.app"


class PermissionSetupError(RuntimeError):
    pass


def _console_uid() -> int:
    uid = os.stat("/dev/console").st_uid
    if uid < 500:
        raise PermissionSetupError("Sign in to the student's Mac account and run the installer there.")
    return uid


def _launch(app: Path, uid: int, mode: str, *args: str) -> bytes:
    # LaunchServices gives the installed app its own privacy identity. 'asuser'
    # selects the login session but does not drop root privileges, so do both.
    with tempfile.TemporaryDirectory(dir="/private/tmp") as directory:
        result = Path(directory) / "result"
        result.touch(mode=0o600)
        os.chown(result, uid, -1)
        os.chmod(directory, 0o711)  # root owns the directory and controls the file name
        subprocess.run(
            ["/bin/launchctl", "asuser", str(uid), "/usr/bin/sudo", "-H", "-u", f"#{uid}",
             "/usr/bin/open", "-n", "-W", "--stdout", str(result), str(app), "--args", mode, *args],
            check=True, timeout=300, cwd="/",
        )
        with result.open("rb") as handle:
            return handle.read(32).strip()


def require_mac_permission(install_dir: Path, default: str) -> str:
    app = install_dir / APP_NAME
    if not (app / "Contents/MacOS/Classroom").is_file():
        raise PermissionSetupError("Use the Mac .pkg from the student's account to set up Screen Recording.")
    try:
        uid = _console_uid()
        reply = _launch(app, uid, "--request", "--diagnostics-" + default)
        # macOS may quit the first process when a user enables recording. Check
        # from a new instance, without presenting another permission request.
        if reply in (b"approved:on", b"approved:off") and uid == _console_uid():
            if _launch(app, uid, "--check") == b"granted" and uid == _console_uid():
                return "on" if reply == b"approved:on" else "off"
    except (OSError, subprocess.SubprocessError) as exc:
        raise PermissionSetupError("Could not check Screen Recording. Retry from the student's Mac account.") from exc
    raise PermissionSetupError(
        "Screen Recording is required. Enable StayQrious Classroom in System Settings > "
        "Privacy & Security > Screen Recording, then run the .pkg again in the student's account."
    )
