"""Test the macOS release gate without network access or Apple credentials."""
import os
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def mac_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    for name in ("APPLE_TEAM_ID", "APPLE_ID", "APPLE_APP_PASSWORD", "APPLE_INSTALLER_IDENTITY"):
        monkeypatch.setenv(name, "test")
    for name in ("codesign", "ditto", "xcrun", "spctl", "productsign", "pkgutil"):
        tool = tmp_path / name
        tool.write_text('''#!/bin/bash
echo "$(basename "$0") $1" >> "$RUNNER_TEMP/steps"
case "$(basename "$0")" in
  codesign) exit "${SIGN_RESULT:-0}" ;;
  productsign) cp "$3" "$4" ;;
  pkgutil) echo 'Developer ID Installer: Example (test)' ;;
  xcrun) printf '{"id":"test","status":"%s"}' "$RESULT" ;;
esac
''')
        tool.chmod(0o755)
    return tmp_path


@pytest.mark.parametrize("mode", ["package", "executable"])
@pytest.mark.parametrize("result", ["Accepted", "Invalid", "In Progress"])
def test_require_explicit_acceptance(mac_tools, monkeypatch, mode, result):
    asset = mac_tools / "asset"
    asset.write_bytes(b"build")
    monkeypatch.setenv("RESULT", result)
    rc = subprocess.call(["bash", "tools/sign_macos.sh", mode, str(asset)])
    assert (rc == 0) == (result == "Accepted")
    steps = (mac_tools / "steps").read_text()
    assert "xcrun notarytool" in steps
    for step in ("xcrun stapler", "spctl --assess"):
        assert (step in steps) == (mode == "package" and result == "Accepted")


def test_invalid_identity_stops_before_notary(mac_tools, monkeypatch):
    monkeypatch.setenv("SIGN_RESULT", "1")
    assert subprocess.call(["bash", "tools/sign_macos.sh", "executable", "build"]) != 0
    assert "xcrun" not in (mac_tools / "steps").read_text()
