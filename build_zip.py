"""Package geohub_qgis/ into DIR/geohub_qgis-<version>.zip for QGIS installation."""

import argparse
import configparser
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PKG = ROOT / "geohub_qgis"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="dist", help="output directory")
    args = parser.parse_args()

    meta = configparser.ConfigParser()
    meta.read(PKG / "metadata.txt", encoding="utf-8")
    version = meta.get("general", "version")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"geohub_qgis-{version}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(PKG.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                zf.write(path, path.relative_to(ROOT).as_posix())
    print(target)


if __name__ == "__main__":
    main()
