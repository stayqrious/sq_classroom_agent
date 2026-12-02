"""Print the version CI builds, and give branch builds a dev suffix.

    python tools/ci_version.py           # prints the release part, e.g. 0.1.0
    python tools/ci_version.py --dev 45  # sets and prints 0.1.0-dev.45 (any other branch)

The suffix is written into sq_classroom/__init__.py of the CI checkout only, so the build,
``--version``, ``status`` and the Mac .pkg all show it. A dev build sorts just before its
release, and is built without the update key, so it never updates itself from the releases.
"""

import argparse
import re
from pathlib import Path

INIT = Path(__file__).resolve().parent.parent / "sq_classroom" / "__init__.py"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", type=int, help="the CI run number, for a branch build")
    args = parser.parse_args()
    text = INIT.read_text()
    version = re.search(r'^__version__ = "([0-9.]+)(?:-dev\.[0-9]+)?"', text, re.M).group(1)  # the release part
    if args.dev is not None:
        version = f"{version}-dev.{args.dev}"
        INIT.write_text(re.sub(r'^__version__ = ".*"', f'__version__ = "{version}"', text, flags=re.M))
    print(version)


if __name__ == "__main__":
    main()
