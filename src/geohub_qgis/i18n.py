"""The plugin's language follows QGIS: Indonesian for an ``id`` locale, English for any other.

Pure, no QGIS imports. ``classFactory`` calls ``set_language`` before the rest
of the plugin is imported, so module-level labels get the right language too.
Strings are written where they are used, both languages side by side, the way
GeoHub's web app does it.
"""

from __future__ import annotations

_language = "id"


def set_language(locale: str | None) -> None:
    """Pick the language for a QGIS locale such as ``id``, ``id_ID`` or ``en_US``."""
    global _language
    _language = "id" if (locale or "").lower().startswith("id") else "en"


def tx(indonesian: str, english: str) -> str:
    return indonesian if _language == "id" else english
