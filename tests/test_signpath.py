import hashlib
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from sq_classroom import installer
from tools.select_windows_release import INSTALLER, select

ROOT = Path(__file__).resolve().parents[1]


def test_only_the_versioned_project_installer_is_selected():
    ns = "{http://signpath.io/artifact-configuration/v1}"
    root = ET.parse(ROOT / ".signpath/windows.xml").getroot()
    assert root.tag == ns + "artifact-configuration"
    assert root.find(f"{ns}parameters/{ns}parameter").attrib == {"name": "version", "required": "true"}
    archive = root.find(ns + "zip-file")
    installer_file, = archive
    assert installer_file.tag == ns + "pe-file"
    assert installer_file.attrib == {
        "path": INSTALLER, "product-name": "StayQrious Classroom", "company-name": "StayQrious",
        "product-version": "${version}", "file-version": "${version}",
    }
    assert [node.tag for node in installer_file] == [ns + "authenticode-sign"]


def test_signed_bytes_are_used_for_the_update_manifest(tmp_path, monkeypatch):
    import json
    from nacl.signing import SigningKey
    from sq_classroom.policy import verify_signed

    output = tmp_path / INSTALLER
    output.write_bytes(b"unsigned")
    signed = tmp_path / "signed"
    signed.mkdir()
    payload = b"verified provider result"
    (signed / INSTALLER).write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    select(tmp_path, digest.upper(), signed)
    key = SigningKey.generate()
    monkeypatch.setenv("UPDATE_SIGNING_KEY", key.encode().hex())
    manifest = tmp_path / "latest.json"
    subprocess.run([sys.executable, str(ROOT / "tools/publish_update.py"), "manifest", "--version", "1.2.3",
                    "--base-url", "https://example.org", "--out", str(manifest),
                    "--file", f"windows={output}"], check=True)
    result = verify_signed(json.loads(manifest.read_text()), key.verify_key.encode().hex())
    assert result["files"]["windows"]["sha256"] == digest
    assert output.read_bytes() == payload


def test_missing_or_changed_signed_output_never_uses_unsigned_fallback(tmp_path):
    output = tmp_path / INSTALLER
    output.write_bytes(b"unsigned")
    signed = tmp_path / "signed"
    signed.mkdir()
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    with pytest.raises(FileNotFoundError):
        select(tmp_path, digest, signed)
    (signed / INSTALLER).write_bytes(b"tampered")
    with pytest.raises(ValueError):
        select(tmp_path, digest, signed)
    assert output.read_bytes() == b"unsigned"


def test_manual_release_still_checks_the_approved_hash(tmp_path):
    (tmp_path / INSTALLER).write_bytes(b"manual")
    select(tmp_path, hashlib.sha256(b"manual").hexdigest())
    with pytest.raises(ValueError):
        select(tmp_path, "")


def test_windows_cancel_precedes_schedule_request_and_install(monkeypatch):
    notices = []
    monkeypatch.setattr(installer, "hide_console", lambda: None)
    monkeypatch.setattr(installer, "is_installed_copy", lambda: False)
    monkeypatch.setattr(installer, "confirm", lambda text: notices.append(text) or False)
    monkeypatch.setattr(installer, "class_hours", lambda: pytest.fail("contacted policy service"))
    monkeypatch.setattr(installer, "install", lambda: pytest.fail("installed before consent"))
    assert installer.windows_setup() == 1
    assert "all accounts" in notices[0] and "PRIVACY.md" in notices[0]
