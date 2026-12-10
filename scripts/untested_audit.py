"""Fail when a public class has nothing in tests/ or scripts/ that names it.

Line coverage says how much ran; it does not say whether anything ever built
a given class. This asks that blunter question: does the class name appear
anywhere under ``tests/`` or ``scripts/`` (outside this script and its
baseline)? Naming is a weak bar, so passing means little; failing means a
class nobody exercises at all.

It is a ratchet. Today's untested classes are in ``untested_baseline.txt``:
a NEW untested class fails, and so does a baseline entry that has since been
covered (delete its line). After deliberately adding or removing a class:

    python scripts/untested_audit.py --update-baseline
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PACKAGES = (REPO / "src" / "geohub_qgis", REPO / "src" / "geohub_client")
HAYSTACK = (REPO / "tests", REPO / "scripts")
BASELINE = Path(__file__).with_name("untested_baseline.txt")
SKIP_DIRS = {"_vendor", "__pycache__"}


def public_classes() -> dict[str, str]:
    """``{class name: module path}`` for top-level public classes."""
    out: dict[str, str] = {}
    for package in PACKAGES:
        for path in sorted(package.rglob("*.py")):
            if SKIP_DIRS & set(path.parts):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in tree.body:
                if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                    out[node.name] = path.relative_to(REPO).as_posix()
    return out


def haystack() -> str:
    me = Path(__file__).resolve()
    texts = []
    for folder in HAYSTACK:
        for path in sorted(folder.rglob("*.py")):
            if path.resolve() != me:
                texts.append(path.read_text(encoding="utf-8"))
    return "\n".join(texts)


def untested() -> list[str]:
    text = haystack()
    return sorted(f"{module}::{name}" for name, module in public_classes().items() if name not in text)


def read_baseline() -> list[str]:
    if not BASELINE.is_file():
        return []
    lines = BASELINE.read_text(encoding="utf-8").splitlines()
    return sorted(line.strip() for line in lines if line.strip() and not line.startswith("#"))


def write_baseline(entries: list[str]) -> None:
    header = (
        "# Public classes that nothing in tests/ or scripts/ names.\n"
        "# This list may only shrink; see scripts/untested_audit.py.\n"
    )
    BASELINE.write_bytes((header + "".join(f"{e}\n" for e in entries)).encode("utf-8"))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update-baseline", action="store_true", help="rewrite the baseline from the current state")
    args = parser.parse_args(argv)
    current = untested()
    if args.update_baseline:
        write_baseline(current)
        print(f"baseline: {len(current)} entries")
        return 0
    baseline = read_baseline()
    new = sorted(set(current) - set(baseline))
    covered = sorted(set(baseline) - set(current))
    for entry in new:
        print(f"untested public class: {entry} (add a test, or --update-baseline if deliberate)")
    for entry in covered:
        print(f"now covered, delete from {BASELINE.name}: {entry}")
    if new or covered:
        return 1
    print(f"ok: {len(current)} untested classes, all in the baseline")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
