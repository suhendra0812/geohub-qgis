"""Pure rules for laying out a cloned dataset in a GeoPackage.

Layer naming, splitting features into one layer per geometry family, the
system columns, and value conversions between GeoJSON properties and the
typed GeoPackage columns. No QGIS or GDAL imports.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import date, datetime, timezone
from typing import Any

from .geometry import dominant_type, family
from .schema import FieldSpec

GEOHUB_ID = "geohub_id"
GEOHUB_VERSION = "geohub_version"
GEOHUB_GEOMTYPE = "geohub_geomtype"
SYSTEM_COLUMNS = (GEOHUB_ID, GEOHUB_VERSION, GEOHUB_GEOMTYPE)
GEOMETRY_COLUMN = "geom"
# Column names a property may not take: system columns, the GPKG primary key
# and the geometry column (SQLite column names are case-insensitive).
RESERVED = {c.lower() for c in SYSTEM_COLUMNS} | {"fid", GEOMETRY_COLUMN}

FAMILY_SUFFIX = {"point": "titik", "line": "garis", "polygon": "area", "none": "tanpa_geometri"}
FAMILY_ORDER = ("point", "line", "polygon", "none")

_FILE_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def layer_name(title: str, fam: str) -> str:
    return f"{title.strip()}_{FAMILY_SUFFIX[fam]}"


def safe_file_stem(title: str, fallback: str = "geohub") -> str:
    """A file name stem that is valid on Windows, macOS and Linux."""
    stem = _FILE_UNSAFE.sub("_", title).strip().rstrip(". ")
    return stem[:120] or fallback


def split_by_family(features: Iterable[dict]) -> tuple[dict[str, list[dict]], int]:
    """Group GeoJSON features by geometry family; GeometryCollections are skipped and counted."""
    groups: dict[str, list[dict]] = {}
    skipped = 0
    for feature in features:
        geom = feature.get("geometry")
        fam = family(geom.get("type") if geom else None)
        if fam == "collection":
            skipped += 1
            continue
        groups.setdefault(fam, []).append(feature)
    return {f: groups[f] for f in FAMILY_ORDER if f in groups}, skipped


def layer_types(groups: dict[str, list[dict]]) -> dict[str, str]:
    """family -> dominant original GeoJSON type, for the families with geometry."""
    return {
        fam: dominant_type(f["geometry"]["type"] for f in feats)
        for fam, feats in groups.items()
        if fam != "none" and feats
    }


def usable_specs(specs: list[FieldSpec]) -> tuple[list[FieldSpec], list[str]]:
    """Drop fields whose names clash with reserved columns or (case-insensitively) each other."""
    kept: list[FieldSpec] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for spec in specs:
        key = spec.name.lower()
        if key in RESERVED or key in seen or not spec.name.strip():
            dropped.append(spec.name)
            continue
        seen.add(key)
        kept.append(spec)
    return kept, dropped


def readonly_fields(specs: list[FieldSpec]) -> list[str]:
    """Never-pushed columns: unregistered properties plus the system columns."""
    return sorted(s.name for s in specs if s.readonly) + list(SYSTEM_COLUMNS)


# ------------------------------------------------------------- values

_TRUE = {"true", "1", "yes", "ya", "y", "t"}
_FALSE = {"false", "0", "no", "tidak", "n", "f"}


def cell_value(kind: str, value: Any) -> Any:
    """Convert a GeoJSON property to the Python value for a column of ``kind``.

    Returns None for values that cannot be represented; dates and datetimes are
    returned as ``date`` / ``datetime`` objects (aware datetimes in UTC).
    """
    if value is None:
        return None
    try:
        if kind == "text":
            return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        if kind == "boolean":
            if isinstance(value, bool):
                return value
            if isinstance(value, (int, float)):
                return value != 0
            text = str(value).strip().lower()
            return True if text in _TRUE else False if text in _FALSE else None
        if kind == "integer":
            if isinstance(value, bool):
                return int(value)
            if isinstance(value, float):
                return int(value) if value.is_integer() else None
            return int(str(value).strip()) if not isinstance(value, int) else value
        if kind == "decimal":
            if isinstance(value, bool):
                return None
            return float(value)
        if kind == "date":
            return date.fromisoformat(str(value).strip()[:10])
        if kind == "datetime":
            return parse_datetime(str(value))
    except (TypeError, ValueError, OverflowError):
        return None
    return None


def parse_datetime(text: str) -> datetime | None:
    """Parse ISO 8601; aware values are converted to UTC, date-only becomes midnight."""
    text = text.strip()
    try:
        if len(text) == 10:
            return datetime.combine(date.fromisoformat(text), datetime.min.time())
        text = text.replace(" ", "T", 1)
        if text[-1:] in ("Z", "z"):
            text = text[:-1] + "+00:00"  # fromisoformat accepts "Z" only from Python 3.11
        value = datetime.fromisoformat(text)
    except ValueError:
        return None
    return value.astimezone(timezone.utc) if value.tzinfo else value


def format_datetime(year: int, month: int, day: int, hour: int, minute: int, second: float, tzflag: int) -> str:
    """ISO 8601 text from OGR date-time parts (tzflag: 0/1 unknown/local, 100 = UTC, ±15 min steps)."""
    whole = int(second)
    millis = round((second - whole) * 1000)
    if millis == 1000:
        whole, millis = whole + 1, 0
    text = f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{whole:02d}"
    if millis:
        text += f".{millis:03d}"
    if tzflag == 100:
        return text + "Z"
    if tzflag > 1:
        offset = (tzflag - 100) * 15
        sign = "+" if offset >= 0 else "-"
        offset = abs(offset)
        return text + f"{sign}{offset // 60:02d}:{offset % 60:02d}"
    return text


def format_date(year: int, month: int, day: int) -> str:
    return f"{year:04d}-{month:02d}-{day:02d}"


# ------------------------------------------------------------- form config


def value_map(domain: dict | None) -> list[tuple[str, Any]] | None:
    """(label, code) pairs of a coded-value domain, in order; None if not coded."""
    if not domain or domain.get("type") not in ("coded", "codedValue"):
        return None
    values = domain.get("values") or domain.get("codedValues") or []
    pairs = []
    for entry in values:
        code = entry.get("code")
        if code is None:
            continue
        label = entry.get("label") or entry.get("name") or str(code)
        pairs.append((str(label), code))
    return pairs or None


def value_range(domain: dict | None) -> tuple[float | None, float | None] | None:
    if not domain or domain.get("type") != "range":
        return None
    return domain.get("min"), domain.get("max")
