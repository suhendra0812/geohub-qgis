"""Guards that keep the plugin portable and the pure modules free of QGIS imports.

``src/`` is put on ``sys.path`` by ``pythonpath`` in pyproject.toml, so both
packages import without an install step.
"""

import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
PLUGIN = SRC / "geohub_qgis"

# Modules that must import without QGIS: the whole client (it is vendored and
# used outside QGIS) and the plugin's pure logic, unit-tested in tests/plugin.
PURE = [
    *sorted((SRC / "geohub_client").rglob("*.py")),
    *(PLUGIN / "edit" / f"{name}.py" for name in ("changes", "conflicts", "pull", "push")),
    *(PLUGIN / "offline" / f"{name}.py" for name in ("geometry", "layout", "reclone", "schema")),
    PLUGIN / "browser" / "buckets.py",
    PLUGIN / "item_info.py",
    PLUGIN / "i18n.py",
    PLUGIN / "layer_source.py",
    PLUGIN / "publish" / "schema.py",
    PLUGIN / "maps" / "model.py",
]
QGIS_IMPORT = re.compile(r"^\s*(?:from|import)\s+(?:qgis|osgeo)\b", re.M)
QT_DIRECT = re.compile(r"^\s*(?:from|import)\s+PyQt[56]\b", re.M)


def pytest_sessionstart(session):
    problems = []
    for path in PURE:
        if QGIS_IMPORT.search(path.read_text(encoding="utf-8")):
            problems.append(f"{path}: pure module must not import qgis or osgeo")
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if QT_DIRECT.search(text):
            problems.append(f"{path}: import Qt via qgis.PyQt, not PyQt5/PyQt6")
        if "exec_(" in text:
            problems.append(f"{path}: use exec(), not exec_()")
    if problems:
        raise SystemExit("Portability violations:\n" + "\n".join(problems))
