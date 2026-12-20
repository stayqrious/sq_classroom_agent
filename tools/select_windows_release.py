"""Use only the verified Windows installer when generating the release manifest."""

import argparse
import hashlib
import os
import shutil
from pathlib import Path

INSTALLER = "StayQrious-Classroom-Setup.exe"


def select(artifacts: Path, approved_sha: str, signpath: Path | None = None):
    target = artifacts / INSTALLER
    candidate = (signpath / INSTALLER) if signpath is not None else target
    with candidate.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != approved_sha.lower():
            raise ValueError("Installer changed since verification")
    if candidate != target:
        shutil.copyfile(candidate, target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--signpath", type=Path)
    args = parser.parse_args()
    select(Path("dist"), os.environ["APPROVED_SHA"], args.signpath)
