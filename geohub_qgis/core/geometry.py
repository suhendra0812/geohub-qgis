"""GeoJSON geometry helpers: type families and single/multi round-trip."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import Literal

Family = Literal["point", "line", "polygon", "none", "collection"]

_FAMILY = {
    "Point": "point",
    "MultiPoint": "point",
    "LineString": "line",
    "MultiLineString": "line",
    "Polygon": "polygon",
    "MultiPolygon": "polygon",
    "GeometryCollection": "collection",
}
_MULTI = {"Point": "MultiPoint", "LineString": "MultiLineString", "Polygon": "MultiPolygon"}
_SINGLE = {multi: single for single, multi in _MULTI.items()}


def family(geojson_type: str | None) -> Family:
    return _FAMILY.get(geojson_type or "", "none")  # type: ignore[return-value]


def to_multi(geom: dict | None) -> dict | None:
    """Promote a single geometry to its Multi* form; other geometries pass through."""
    if geom is None or geom.get("type") not in _MULTI:
        return geom
    return {"type": _MULTI[geom["type"]], "coordinates": [geom["coordinates"]]}


def restore_type(geom: dict | None, original_type: str | None) -> dict | None:
    """Undo `to_multi` when the feature was originally single and still has one part."""
    if geom is None or original_type is None:
        return geom
    single = _SINGLE.get(geom.get("type"))
    if single is None or original_type != single:
        return geom
    parts = geom["coordinates"]
    if len(parts) != 1:
        return geom
    return {"type": single, "coordinates": parts[0]}


def dominant_type(types: Iterable[str]) -> str:
    """Most frequent type; on a tie prefer the single (non-Multi) type."""
    counts = Counter(types)
    if not counts:
        raise ValueError("no geometry types given")
    return max(counts, key=lambda t: (counts[t], t in _MULTI))
