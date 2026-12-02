import base64
import hashlib
import json

import pytest
from nacl.signing import SigningKey

from sq_classroom import config, installer, updater
from sq_classroom.policy import PolicyError

KEY = SigningKey(bytes(range(32)))
PUBLIC = KEY.verify_key.encode().hex()


def signed(manifest, key=KEY):
    raw = json.dumps(manifest).encode()
    return {"payload": base64.b64encode(raw).decode(), "sig": base64.b64encode(key.sign(raw).signature).decode()}


@pytest.fixture
def release(tmp_path, monkeypatch):
    """A published "new version" file, the installed agent, and an updates folder."""
    new_file = tmp_path / "published" / "agent-new"
    new_file.parent.mkdir()
    new_file.write_bytes(b"new agent build")
    installed = tmp_path / "install" / "sq-classroom"
    installed.parent.mkdir()
    installed.write_bytes(b"current agent build")
    monkeypatch.setattr(installer, "installed_exe", lambda: installed)
    monkeypatch.setattr(installer, "service_arguments", lambda: ["run", "--policy-url", "file:///p.json"])
    monkeypatch.setattr(updater, "platform_key", lambda: "macos-arm64")

    def manifest(version="0.2.0", percent=100):
        return {"version": version, "rollout_percent": percent, "files": {"macos-arm64": {
            "url": new_file.as_uri(), "sha256": hashlib.sha256(new_file.read_bytes()).hexdigest(), "size": 15}}}

    return manifest, tmp_path / "install" / "updates"


def make_updater(directory, document, started):
    return updater.Updater(url="https://example.com/latest.json", public_key_hex=PUBLIC, directory=directory,
                           current_version="0.1.0", fetch=lambda url: document, start=started.append)


def test_newer_version_is_downloaded_checked_and_handed_to_the_helper(release):
    manifest, directory = release
    started = []
    message = make_updater(directory, signed(manifest()), started).check()
    assert message == "started the update to 0.2.0"
    (helper, command, *rest) = started[0]
    assert helper.endswith(updater.HELPER_NAME) and command == "update-helper"
    assert rest[:4] == ["--new", str(directory / "sq-classroom-0.2.0"), "--new-version", "0.2.0"]
    assert rest[-2:] == ["--policy-url", "file:///p.json"]  # the helper installs with the same settings
    assert (directory / "sq-classroom-0.2.0").read_bytes() == b"new agent build"
    assert (directory / updater.HELPER_NAME).read_bytes() == b"current agent build"  # the fallback
    assert json.loads((directory / "expect").read_text())["nonce"] == rest[5]


@pytest.mark.parametrize("case", ["same", "older", "failed", "applied", "no file", "rollout 0"])
def test_no_update_when_not_wanted(release, case):
    manifest, directory = release
    m = manifest()
    if case == "same":
        m["version"] = "0.1.0"
    elif case == "older":
        m["version"] = "0.0.9"
    elif case == "failed":
        directory.mkdir(parents=True)
        (directory / "state.json").write_text(json.dumps({"applied": "0", "failed": ["0.2.0"]}))
    elif case == "applied":
        directory.mkdir(parents=True)
        (directory / "state.json").write_text(json.dumps({"applied": "0.2.0", "failed": []}))
    elif case == "no file":
        m["files"] = {"windows": m["files"]["macos-arm64"]}
    elif case == "rollout 0":
        m["rollout_percent"] = 0
    started = []
    assert make_updater(directory, signed(m), started).check() is None
    assert started == []


def test_unsigned_or_tampered_manifests_and_files_are_refused(release):
    manifest, directory = release
    started = []
    with pytest.raises(PolicyError):  # signed with someone else's key
        make_updater(directory, signed(manifest(), SigningKey(bytes(32))), started).check()
    bad = manifest()
    bad["files"]["macos-arm64"]["sha256"] = "0" * 64  # the file doesn't match the signed fingerprint
    with pytest.raises(PolicyError):
        make_updater(directory, signed(bad), started).check()
    assert started == []
    assert not (directory / "sq-classroom-0.2.0").exists()


def test_manifest_validation():
    good = {"version": "1.2.3", "files": {"windows": {"url": "https://x/y.exe", "sha256": "a" * 64}}}
    assert updater.validate_manifest(good)
    for change in ({"version": "one"}, {"rollout_percent": 101}, {"files": []},
                   {"files": {"windows": {"url": "http://x", "sha256": "a" * 64}}},
                   {"files": {"windows": {"url": "https://x", "sha256": "zz"}}}):
        with pytest.raises(PolicyError):
            updater.validate_manifest({**good, **change})


def test_rollout_slices_are_stable():
    devices = [f"device-{n}" for n in range(1000)]
    ten = [d for d in devices if updater.in_rollout(d, 10)]
    assert 50 < len(ten) < 150  # about 10%
    assert ten == [d for d in devices if updater.in_rollout(d, 10)]  # the same devices every time
    assert set(ten) <= {d for d in devices if updater.in_rollout(d, 50)}  # widening keeps them in
    assert all(updater.in_rollout(d, 100) for d in devices) and not any(updater.in_rollout(d, 0) for d in devices)


def helper_setup(tmp_path, monkeypatch):
    directory = tmp_path / "updates"
    directory.mkdir()
    new = directory / "sq-classroom-0.2.0"
    new.write_bytes(b"new")
    (directory / "expect").write_text(json.dumps({"nonce": "n1", "version": "0.2.0"}))
    monkeypatch.setattr(installer, "service_arguments", lambda: ["run", "--policy-url", "file:///p.json"])
    monkeypatch.setattr(installer, "current_exe", lambda: directory / updater.HELPER_NAME)
    monkeypatch.setattr(config, "UPDATE_HEALTH_TIMEOUT_SECONDS", 20)
    return directory, new


def test_helper_keeps_a_new_version_that_reports_working(tmp_path, monkeypatch):
    directory, new = helper_setup(tmp_path, monkeypatch)
    runs = []

    def run(args):
        runs.append(args)
        (directory / "healthy").write_text(json.dumps({"nonce": "n1", "version": "0.2.0"}))  # the new agent
        return 0

    assert updater.run_helper(new, "0.2.0", "n1", directory, run=run, sleep=lambda s: None) is True
    assert runs == [[str(new), "install", "--policy-url", "file:///p.json"]]
    assert json.loads((directory / "state.json").read_text()) == {"applied": "0.2.0", "failed": []}
    assert not any((directory / name).exists() for name in ("expect", "healthy", "helper.pid", new.name))


@pytest.mark.parametrize("problem", ["install fails", "never reports working", "can't run"])
def test_helper_rolls_back_a_new_version_that_doesnt_work(tmp_path, monkeypatch, problem):
    directory, new = helper_setup(tmp_path, monkeypatch)
    runs, clock = [], [0.0]

    def run(args):
        runs.append(args)
        if args[0] == str(new) and problem == "can't run":
            raise OSError("Exec format error")
        return 1 if (args[0] == str(new) and problem == "install fails") else 0

    def sleep(seconds):
        clock[0] += seconds

    assert updater.run_helper(new, "0.2.0", "n1", directory, run=run, sleep=sleep, monotonic=lambda: clock[0]) is False
    assert runs[-1] == [str(directory / updater.HELPER_NAME), "install", "--policy-url", "file:///p.json"]
    assert json.loads((directory / "state.json").read_text()) == {"applied": "0", "failed": ["0.2.0"]}


def test_new_agent_reports_working_after_a_while(tmp_path, monkeypatch):
    (tmp_path / "expect").write_text(json.dumps({"nonce": "n1", "version": "0.2.0"}))
    clock = [100.0]
    agent_updater = updater.Updater(url="u", public_key_hex=PUBLIC, directory=tmp_path, monotonic=lambda: clock[0])
    agent_updater.report_healthy_if_due()
    assert not (tmp_path / "healthy").exists()  # not yet: it has to keep running for a while
    clock[0] += config.UPDATE_HEALTHY_AFTER_SECONDS
    agent_updater.report_healthy_if_due()
    assert json.loads((tmp_path / "healthy").read_text())["nonce"] == "n1"


def test_an_agent_started_before_the_update_never_reports(tmp_path):
    clock = [0.0]
    agent_updater = updater.Updater(url="u", public_key_hex=PUBLIC, directory=tmp_path, monotonic=lambda: clock[0])
    (tmp_path / "expect").write_text(json.dumps({"nonce": "n1", "version": "0.2.0"}))  # written after it started
    clock[0] += 1000
    agent_updater.report_healthy_if_due()
    assert not (tmp_path / "healthy").exists()


def test_updates_are_off_without_a_key(monkeypatch):
    monkeypatch.setattr(installer, "IS_COMPILED", True)
    monkeypatch.setattr(config, "UPDATE_PUBLIC_KEY_HEX", "")
    assert updater.Updater(url="u").enabled is False
    assert updater.Updater(url="u", public_key_hex=PUBLIC).enabled is True


def test_branch_dev_builds_sort_just_before_their_release():
    order = ["0.0.9", "0.1.0-dev.3", "0.1.0-dev.12", "0.1.0", "0.1.1-dev.1", "0.1.1", "0.2"]
    keys = [updater.parse_version(v) for v in order]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
    assert updater.parse_version("0.2") == updater.parse_version("0.2.0")
    for bad in ("0.1.0-dev.", "0.1.0-dev.x", "one", "0.1.0-beta"):
        with pytest.raises(ValueError):
            updater.parse_version(bad)


def test_a_dev_build_takes_a_newer_release(release):
    manifest, directory = release
    started = []
    agent_updater = make_updater(directory, signed(manifest("0.1.0")), started)
    agent_updater.current_version = "0.1.0-dev.7"
    assert agent_updater.check() == "started the update to 0.1.0"
