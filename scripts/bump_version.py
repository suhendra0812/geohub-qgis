"""Set the plugin and client version (see docs/VERSIONING.md).

Usage: python scripts/bump_version.py X.Y.Z

Writes ``version=`` in src/geohub_qgis/metadata.txt and ``__version__`` in
src/geohub_client/_version.py. Refuses a version without a CHANGELOG section.
Does not commit or tag.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
METADATA = REPO_ROOT / "src" / "geohub_qgis" / "metadata.txt"
CLIENT_VERSION = REPO_ROOT / "src" / "geohub_client" / "_version.py"
CHANGELOG = REPO_ROOT / "CHANGELOG.md"

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def _replace_once(path: Path, pattern: str, replacement: str) -> None:
    text = path.read_text(encoding="utf-8")
    new, count = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if count != 1:
        raise SystemExit(f"{path}: no line matching {pattern!r}")
    path.write_bytes(new.encode("utf-8"))  # bytes: keep LF on Windows


def bump(version: str) -> None:
    if not SEMVER.match(version):
        raise SystemExit("usage: bump_version.py X.Y.Z (no pre-release labels)")
    if not re.search(rf"^## \[{re.escape(version)}\]", CHANGELOG.read_text(encoding="utf-8"), re.MULTILINE):
        raise SystemExit(f"CHANGELOG.md has no '## [{version}]' section; add it first")
    _replace_once(METADATA, r"^version=.*$", f"version={version}")
    _replace_once(CLIENT_VERSION, r'^__version__ = ".*"$', f'__version__ = "{version}"')


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        raise SystemExit("usage: bump_version.py X.Y.Z")
    bump(argv[0])
    print(f"version set to {argv[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
