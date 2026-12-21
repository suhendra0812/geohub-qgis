#!/usr/bin/env python3
"""Build a QGIS-installable zip of the geohub_qgis plugin.

QGIS expects a zip whose top-level folder is the plugin, with metadata.txt and
__init__.py at its root. The repository keeps two packages under ``src/``:
the plugin (``geohub_qgis``) and the stdlib-only client (``geohub_client``).
This script:

  1. stages ``src/geohub_qgis`` in ``build/geohub_qgis``;
  2. vendors ``src/geohub_client`` into ``build/geohub_qgis/_vendor/``. No
     import rewriting: the plugin's ``__init__`` registers the vendored copy in
     ``sys.modules`` as ``geohub_client``;
  3. drops caches and dev-only files;
  4. writes the changelog QGIS shows in *Manage and Install Plugins* from
     CHANGELOG.md into the staged metadata.txt only;
  5. zips the result as ``<out>/geohub_qgis-<version>.zip``.

Run from anywhere:

    python scripts/make_zip.py [--out DIR]
"""

from __future__ import annotations

import argparse
import configparser
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
PLUGIN = "geohub_qgis"
CLIENT = "geohub_client"

_PRUNE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "tests", ".venv"}
_PRUNE_SUFFIXES = (".pyc", ".pyo", ".bak", ".swp", ".swo")


def plugin_version() -> str:
    meta = configparser.ConfigParser()
    meta.read(SRC / PLUGIN / "metadata.txt", encoding="utf-8")
    return meta.get("general", "version")


def stage(build_dir: Path) -> Path:
    """Copy the plugin with the vendored client into ``build_dir``; return the plugin folder."""
    if not (SRC / PLUGIN / "metadata.txt").is_file():
        raise SystemExit(f"expected {SRC / PLUGIN / 'metadata.txt'}")
    if build_dir.exists():
        shutil.rmtree(build_dir)
    staged = build_dir / PLUGIN
    ignore = shutil.ignore_patterns(*_PRUNE_DIRS, *(f"*{s}" for s in _PRUNE_SUFFIXES))
    shutil.copytree(SRC / PLUGIN, staged, ignore=ignore)
    vendor = staged / "_vendor"
    vendor.mkdir()
    (vendor / "__init__.py").write_text(
        "# Vendored packages. Import them by their canonical name (geohub_client):\n"
        "# the plugin's __init__ registers the vendored copy in sys.modules.\n",
        encoding="utf-8",
    )
    shutil.copytree(SRC / CLIENT, vendor / CLIENT, ignore=ignore)
    _write_changelog_into(staged / "metadata.txt")
    if (REPO_ROOT / "LICENSE").is_file():
        shutil.copyfile(REPO_ROOT / "LICENSE", staged / "LICENSE")
    return staged


def build(out_dir: Path, build_dir: Path) -> Path:
    staged = stage(build_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{PLUGIN}-{plugin_version()}.zip"
    if target.exists():
        target.unlink()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(staged):
            dirs.sort()
            for name in sorted(files):
                path = Path(root) / name
                zf.write(path, path.relative_to(staged.parent).as_posix())
    return target


# ---------------------------------------------------------------- changelog


def _plain(text: str) -> str:
    """Strip markdown QGIS would show as literal punctuation."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\w)\*(.+?)\*(?!\w)", r"\1", text)
    return text.replace("`", "")


def changelog_field(source: Path, limit: int = 3) -> str:
    """The metadata ``changelog=`` value: the newest ``limit`` releases of CHANGELOG.md."""
    if not source.is_file():
        return ""
    out: list[str] = []
    seen = 0
    for line in source.read_text(encoding="utf-8").splitlines():
        if line.startswith("[") and "]: " in line:
            break  # link references at the bottom
        if line.startswith("## "):
            if seen and out and not out[-1].startswith("  "):
                out.pop()  # the previous release had no entries (an empty Unreleased)
                seen -= 1
            seen += 1
            if seen > limit:
                break
            out.append(line[3:].replace("[", "").replace("]", "").strip())
            continue
        stripped = line.strip()
        if seen == 0 or not stripped:
            continue
        if stripped.startswith("### "):
            out.append(f"  {_plain(stripped[4:])}:")
        else:
            out.append(f"  {_plain(stripped.lstrip('- '))}")
    if not out:
        return ""
    # Continuation lines must be indented for QGIS's metadata parser.
    body = "\n".join(f"    {entry}" for entry in out[1:])
    return f"{out[0]}\n{body}" if body else out[0]


def _write_changelog_into(metadata: Path) -> None:
    field = changelog_field(REPO_ROOT / "CHANGELOG.md")
    if not field:
        return
    text = metadata.read_text(encoding="utf-8")
    pattern = re.compile(r"^changelog\s*=.*?(?=^\w+\s*=|\Z)", re.MULTILINE | re.DOTALL)
    replacement = f"changelog={field}\n"
    if pattern.search(text):
        # A function, not a string: re.sub would read backslashes in the prose as escapes.
        text = pattern.sub(lambda _m: replacement, text, count=1)
    else:
        text = text.rstrip("\n") + "\n" + replacement
    metadata.write_text(text, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(REPO_ROOT / "dist"), help="output directory (default: dist/)")
    parser.add_argument("--build-dir", default=str(REPO_ROOT / "build"), help="staging directory (default: build/)")
    args = parser.parse_args()
    target = build(Path(args.out), Path(args.build_dir))
    print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
