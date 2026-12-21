"""The plugin zip: layout, vendored client and the import alias that makes it work."""

import importlib
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import make_zip  # noqa: E402


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("zip")
    return make_zip.build(tmp / "dist", tmp / "build")


def test_zip_layout(built):
    assert built.name == f"geohub_qgis-{make_zip.plugin_version()}.zip"
    names = zipfile.ZipFile(built).namelist()
    assert "geohub_qgis/metadata.txt" in names
    assert "geohub_qgis/__init__.py" in names
    assert "geohub_qgis/LICENSE" in names
    assert "geohub_qgis/_vendor/geohub_client/client.py" in names
    assert not [n for n in names if "__pycache__" in n or n.endswith(".pyc")]
    assert all(n.startswith("geohub_qgis/") for n in names)


def test_vendored_client_resolves_under_its_canonical_name(built, tmp_path):
    zipfile.ZipFile(built).extractall(tmp_path)
    # A fresh interpreter without src/ on the path: only the vendored copy exists.
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]);"
        "import geohub_qgis, geohub_client, geohub_client.urls;"
        "assert geohub_client.__file__.replace('\\\\', '/').endswith('geohub_qgis/_vendor/geohub_client/__init__.py'),"
        " geohub_client.__file__;"
        "assert sys.modules['geohub_qgis._vendor.geohub_client'] is geohub_client;"
        "print('ok')"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code, str(tmp_path)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"


def test_changelog_field_from_markdown(tmp_path):
    source = tmp_path / "CHANGELOG.md"
    source.write_text(
        "# Changelog\n\n## [0.2.0] - 2026-12-10\n\n### Changed\n\n- **Bold** and `code`\n\n"
        "## [0.1.0] - 2026-12-03\n\n- First\n",
        encoding="utf-8",
    )
    assert make_zip.changelog_field(source, limit=1) == "0.2.0 - 2026-12-10\n      Changed:\n      Bold and code"


def test_changelog_field_skips_empty_unreleased_and_links(tmp_path):
    source = tmp_path / "CHANGELOG.md"
    source.write_text(
        "# Changelog\n\n## [Unreleased]\n\n## [0.2.0] - 2026-12-10\n\n- Two\n\n"
        "[Unreleased]: https://example.test/compare\n",
        encoding="utf-8",
    )
    assert make_zip.changelog_field(source) == "0.2.0 - 2026-12-10\n      Two"


def test_source_checkout_uses_src_client():
    import geohub_client

    importlib.import_module("geohub_qgis")
    assert Path(geohub_client.__file__).parent == ROOT / "src" / "geohub_client"
