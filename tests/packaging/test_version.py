"""One version across the plugin, the client and the changelog."""

import configparser
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import bump_version  # noqa: E402

from geohub_client import __version__ as client_version  # noqa: E402


def _plugin_version() -> str:
    meta = configparser.ConfigParser()
    meta.read(ROOT / "src" / "geohub_qgis" / "metadata.txt", encoding="utf-8")
    return meta.get("general", "version")


def test_plugin_and_client_versions_match():
    assert _plugin_version() == client_version


def test_version_is_plain_semver():
    assert bump_version.SEMVER.match(_plugin_version())


def test_changelog_has_a_section_for_the_version():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(rf"^## \[{re.escape(_plugin_version())}\] - \d{{4}}-\d{{2}}-\d{{2}}$", text, re.MULTILINE)


@pytest.mark.parametrize("bad", ["1.0", "1.0.0-alpha.1", "v1.0.0", "01.0.0"])
def test_bump_rejects_malformed_versions(bad):
    with pytest.raises(SystemExit):
        bump_version.bump(bad)


def test_bump_requires_a_changelog_section():
    with pytest.raises(SystemExit, match="no '## \\[99.0.0\\]' section"):
        bump_version.bump("99.0.0")
