#!/usr/bin/env python3
"""Install the plugin from this checkout into a local QGIS profile.

Stages the plugin exactly as the zip ships it (vendored client included) and
copies it to ``<profile>/python/plugins/geohub_qgis``, replacing what is there.
Restart QGIS (or use Plugin Reloader) afterwards.

    python scripts/install_local.py                      # default profile
    python scripts/install_local.py --profile work
    python scripts/install_local.py --plugins-dir PATH   # any plugins folder
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_zip import PLUGIN, stage  # noqa: E402


def default_plugins_dir(profile: str) -> Path:
    if sys.platform == "win32":
        base = Path(os.environ["APPDATA"]) / "QGIS" / "QGIS4"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "QGIS" / "QGIS4"
    else:
        base = Path.home() / ".local" / "share" / "QGIS" / "QGIS4"
    return base / "profiles" / profile / "python" / "plugins"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--profile", default="default", help="QGIS profile name (default: default)")
    parser.add_argument("--plugins-dir", help="plugins folder; overrides --profile")
    args = parser.parse_args()
    plugins = Path(args.plugins_dir) if args.plugins_dir else default_plugins_dir(args.profile)
    plugins.mkdir(parents=True, exist_ok=True)
    target = plugins / PLUGIN
    with tempfile.TemporaryDirectory() as tmp:
        staged = stage(Path(tmp) / "build")
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(staged, target)
    print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
