import ast
from pathlib import Path

import pytest

from geohub_qgis.i18n import set_language, tx

SOURCES = Path(__file__).resolve().parents[2] / "src" / "geohub_qgis"


@pytest.fixture(autouse=True)
def _restore_indonesian():
    yield
    set_language("id")


@pytest.mark.parametrize(("locale", "expected"), [("id", "ya"), ("id_ID", "ya"), ("en_US", "yes"), ("fr", "yes"), ("", "yes"), (None, "yes")])
def test_language_follows_the_locale(locale, expected):
    set_language(locale)
    assert tx("ya", "yes") == expected


def _placeholders(node: ast.expr) -> list[str]:
    if isinstance(node, ast.JoinedStr):
        return sorted(ast.unparse(v.value) for v in node.values if isinstance(v, ast.FormattedValue))
    return []


def test_both_languages_of_every_formatted_message_use_the_same_values():
    for path in SOURCES.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tx" and len(node.args) == 2:
                indonesian, english = node.args
                if isinstance(indonesian, ast.JoinedStr):
                    # nested tx() calls differ by design; compare the values around them
                    strip = [[p for p in _placeholders(a) if "tx(" not in p] for a in (indonesian, english)]
                    assert strip[0] == strip[1], f"{path.name}:{node.lineno}"
