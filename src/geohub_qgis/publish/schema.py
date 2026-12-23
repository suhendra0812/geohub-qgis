"""Describe a QGIS vector layer as a GeoHub dataset. Pure, no QGIS imports.

The QGIS side (``vector.py``) reads the layer and passes plain values here:
the WKB type name, field names with Qt type ids, and feature values.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from collections.abc import Iterable
from typing import Any

from ..i18n import tx

GEOMETRY_TYPES = ("Point", "LineString", "Polygon", "MultiPoint", "MultiLineString", "MultiPolygon")
MAX_FIELD_LENGTH = 63  # GeoHub's column name limit (MAX_FIELD_LEN)

# QMetaType ids, equal in Qt 5 (QVariant.Type) and Qt 6 for these basic types.
_TYPE_KIND = {
    1: "boolean",
    2: "integer", 3: "integer", 4: "integer", 5: "integer", 32: "integer", 33: "integer", 35: "integer", 36: "integer",
    6: "decimal", 38: "decimal",
    7: "text", 10: "text", 34: "text", 15: "text",  # QChar, QString, char, QTime (GeoHub has no time type)
    14: "date", 16: "datetime",
}  # fmt: skip
# GeoHub knows text, integer, decimal, boolean and date; a datetime travels as an ISO string in a date column.
_DATA_TYPE = {"text": "text", "integer": "integer", "decimal": "decimal", "boolean": "boolean", "date": "date", "datetime": "date"}

_WKB_SUFFIX = re.compile(r"(ZM|Z|M|25D)$")
_UNSAFE = re.compile(r"[^A-Za-z0-9_]")


def geometry_type_from_wkb(name: str) -> str:
    """The GeoHub geometry type for a QGIS WKB type name (``MultiPolygonZ`` -> ``MultiPolygon``).

    Raises ValueError for layers without geometry or with curved or collection types.
    """
    base = _WKB_SUFFIX.sub("", name or "")
    if base not in GEOMETRY_TYPES:
        raise ValueError(tx(f"jenis geometri {name or tx('tanpa geometri', 'no geometry')} tidak didukung (pakai titik, garis atau poligon)", f"geometry type {name or tx('tanpa geometri', 'no geometry')} is not supported (use points, lines or polygons)"))
    return base


def field_kind(type_id: int) -> str | None:
    """``text``/``integer``/... for a Qt type id, or None for types GeoHub cannot store (lists, maps, blobs)."""
    return _TYPE_KIND.get(type_id)


def safe_field_names(names: Iterable[str]) -> list[str]:
    """GeoHub column names for ``names``: letters, digits and ``_``, not starting with a digit or ``__``.

    Unsafe characters become ``_``, a clash (case-insensitive) gets ``_2``, ``_3``, ...
    """
    out: list[str] = []
    taken: set[str] = set()
    for original in names:
        name = _UNSAFE.sub("_", original.strip()) or tx("kolom", "column")
        if name[0].isdigit() or name.startswith("__"):
            name = "f_" + name.lstrip("_")
        name = name[:MAX_FIELD_LENGTH]
        candidate, n = name, 1
        while candidate.lower() in taken:
            n += 1
            suffix = f"_{n}"
            candidate = name[: MAX_FIELD_LENGTH - len(suffix)] + suffix
        taken.add(candidate.lower())
        out.append(candidate)
    return out


def dataset_config(geometry_type: str, columns: list[tuple[str, str, str]]) -> dict[str, Any]:
    """``config`` for ``POST /api/assets``; ``columns`` are ``(name, alias, kind)``."""
    return {
        "kind": "vector",
        "geometry_type": geometry_type,
        "crs": "EPSG:4326",
        "schema": [
            {"name": name, "alias": alias, "dataType": _DATA_TYPE[kind], "nullable": True} for name, alias, kind in columns
        ],
    }


def json_value(kind: str, value: Any) -> Any:
    """A feature value as JSON: NaN/inf and unsupported values become None."""
    if value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if kind == "boolean":
        return bool(value)
    if kind == "integer":
        return int(value)
    if kind == "decimal":
        return float(value)
    return value if isinstance(value, str) else str(value)


def to_multi_type(geometry: dict | None, geometry_type: str) -> dict | None:
    """Promote a single-part geometry when the dataset is declared Multi*; drop other mismatches."""
    if geometry is None:
        return None
    kind = geometry.get("type")
    if kind == geometry_type:
        return geometry
    if geometry_type == f"Multi{kind}":
        return {"type": geometry_type, "coordinates": [geometry["coordinates"]]}
    return None


def batch_ops(
    ops: Iterable[dict[str, Any]], max_ops: int = 1000, max_bytes: int = 8 * 1024 * 1024
) -> Iterable[list[dict[str, Any]]]:
    """Group ops into push requests of at most ``max_ops`` ops and about ``max_bytes`` of JSON.

    The server accepts 1000 ops per request; the byte cap keeps a request of
    big polygons well inside its 60 second timeout. An op larger than the cap
    still goes out, alone.
    """
    batch: list[dict[str, Any]] = []
    size = 0
    for op in ops:
        op_size = len(json.dumps(op, separators=(",", ":")))
        if batch and (len(batch) >= max_ops or size + op_size > max_bytes):
            yield batch
            batch, size = [], 0
        batch.append(op)
        size += op_size
    if batch:
        yield batch


def upsert_op(properties: dict[str, Any], geometry: dict | None, feature_id: str | None = None) -> dict[str, Any]:
    """A sync op creating one feature (no ``base_version``), with a client-generated id."""
    return {"op": "upsert", "id": feature_id or str(uuid.uuid4()), "geometry": geometry, "properties": properties}
