"""Guards that keep the plugin portable and the core free of QGIS imports."""

import re
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "geohub_qgis"
CORE_FORBIDDEN = re.compile(r"^\s*(?:from|import)\s+(?:qgis|osgeo)\b", re.M)
QT_DIRECT = re.compile(r"^\s*(?:from|import)\s+PyQt[56]\b", re.M)


def pytest_sessionstart(session):
    problems = []
    for path in (PKG / "core").rglob("*.py"):
        if CORE_FORBIDDEN.search(path.read_text(encoding="utf-8")):
            problems.append(f"{path}: core must not import qgis or osgeo")
    for path in PKG.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if QT_DIRECT.search(text):
            problems.append(f"{path}: import Qt via qgis.PyQt, not PyQt5/PyQt6")
        if "exec_(" in text:
            problems.append(f"{path}: use exec(), not exec_()")
    if problems:
        raise SystemExit("Portability violations:\n" + "\n".join(problems))
