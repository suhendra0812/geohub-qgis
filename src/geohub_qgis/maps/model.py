"""Map Studio's saved map document (an asset of type ``map``), read and written as plain data.

Pure, no QGIS imports. A map's ``config`` holds the basemap id, the view
(center, zoom) and the layers; hosted datasets are referenced by ``assetId``,
other layers carry GeoJSON, an OGC/XYZ service source or a raster URL.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from ..i18n import tx

DEFAULT_BASEMAP = "ofm-liberty"
TAGS = ["map-studio", "peta"]
MAP_VERSION = "qgis-plugin"

# Raster basemaps QGIS can draw as XYZ. The vector ones (OpenFreeMap) have no fixed tile URL, so
# they are drawn with OpenStreetMap instead.
BASEMAP_XYZ: dict[str, tuple[str, str]] = {
    "osm-standard": ("OpenStreetMap", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
    "esri-satellite": (
        "ESRI World Imagery",
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    ),
    "opentopomap": ("OpenTopoMap", "https://tile.opentopomap.org/{z}/{x}/{y}.png"),
}
_OSM_FALLBACK = "osm-standard"
_MERCATOR_WORLD = 40075016.68557849
_MAPLIBRE_TILE = 512  # MapLibre zoom levels are for 512 px tiles

DEFAULT_STYLE: dict[str, Any] = {
    "fillColor": "#3388ff",
    "fillOpacity": 0.4,
    "strokeColor": "#1d4ed8",
    "strokeWidth": 2,
    "circleColor": "#3388ff",
    "circleRadius": 6,
    "circleStrokeColor": "#ffffff",
    "circleStrokeWidth": 1,
}


@dataclass
class MapLayer:
    """One layer of a saved map, classified by how QGIS can draw it."""

    id: str
    name: str
    kind: str  # dataset | geojson | xyz | wms | wmts | wfs | unsupported
    visible: bool = True
    opacity: float = 1.0
    geometry_type: str = "Polygon"
    style: dict[str, Any] = field(default_factory=dict)
    renderer: dict[str, Any] | None = None
    labels: dict[str, Any] | None = None
    asset_id: str | None = None
    data: dict[str, Any] | None = None
    ogc: dict[str, Any] | None = None
    note: str = ""  # why it is unsupported, or what part of it is not applied


@dataclass
class MapSpec:
    title: str
    basemap_id: str
    center: tuple[float, float]
    zoom: float
    layers: list[MapLayer]


def _classify(raw: dict[str, Any]) -> tuple[str, str]:
    ogc = raw.get("ogc") or {}
    if ogc or raw.get("serviceType"):
        service = str(ogc.get("serviceType") or raw.get("serviceType") or "").upper()
        if service in ("XYZ", "TMS"):
            return "xyz", ""
        if service == "WMS":
            return "wms", ""
        if service == "WMTS":
            return "wmts", ""
        if service == "WFS":
            return "wfs", ""
        return "unsupported", tx(f"jenis layanan {service or '?'} tidak didukung", f"service type {service or '?'} is not supported")
    if raw.get("itemType") == "raster":
        return "unsupported", tx("layer raster hosted (COG) belum didukung", 'hosted raster (COG) layers are not supported yet')
    if raw.get("itemType") == "live":
        return "unsupported", tx("layer live belum didukung", 'live layers are not supported yet')
    if raw.get("assetId") and not raw.get("data"):
        return "dataset", ""
    if (raw.get("data") or {}).get("features") is not None:
        return "geojson", ""
    return "unsupported", tx("layer tidak punya sumber data", 'the layer has no data source')


def parse_map(config: dict[str, Any], fallback_title: str = "") -> MapSpec:
    """Read an asset's ``config`` (tolerates missing keys, as older saved maps lack some)."""
    layers: list[MapLayer] = []
    # Map Studio stores layers top first, QGIS adds them bottom first.
    for raw in config.get("layers") or []:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        kind, note = _classify(raw)
        notes = [note] if note else []
        renderer = raw.get("renderer")
        if renderer and renderer.get("type") not in (None, "single", "unique", "graduated"):
            renderer = None
        if (raw.get("filter") or {}).get("enabled"):
            notes.append(tx("filter peta tidak diterapkan", 'the map filter is not applied'))
        layers.append(
            MapLayer(
                id=str(raw["id"]),
                name=str(raw.get("name") or raw["id"]),
                kind=kind,
                visible=raw.get("visible") is not False,
                opacity=float(raw["opacity"]) if isinstance(raw.get("opacity"), int | float) else 0.9,
                geometry_type=str(raw.get("geometryType") or "Polygon").replace("Multi", ""),
                style={**DEFAULT_STYLE, **(raw.get("style") or {})},
                renderer=renderer,
                labels=raw.get("labels") if (raw.get("labels") or {}).get("enabled") else None,
                asset_id=raw.get("assetId") or None,
                data=raw.get("data"),
                ogc=raw.get("ogc"),
                note="; ".join(notes),
            )
        )
    center = config.get("center") or [0, 0]
    return MapSpec(
        title=str(config.get("title") or fallback_title),
        basemap_id=str(config.get("basemapId") or DEFAULT_BASEMAP),
        center=(float(center[0]), float(center[1])),
        zoom=float(config.get("zoom") or 0),
        layers=layers,
    )


def basemap_xyz(basemap_id: str) -> tuple[str, str, str]:
    """``(name, xyz url, note)`` for ``basemap_id``; ``note`` says when another basemap stands in."""
    if basemap_id in BASEMAP_XYZ:
        name, url = BASEMAP_XYZ[basemap_id]
        return name, url, ""
    name, url = BASEMAP_XYZ[_OSM_FALLBACK]
    return name, url, tx(f"basemap {basemap_id} diganti OpenStreetMap", f"basemap {basemap_id} replaced with OpenStreetMap")


def extent_for_view(
    center: tuple[float, float], zoom: float, width_px: int, height_px: int
) -> tuple[float, float, float, float]:
    """The EPSG:3857 extent ``(xmin, ymin, xmax, ymax)`` a MapLibre view (lon/lat center, zoom) shows in a canvas of that size."""
    lon, lat = center
    lat = max(-85.0511, min(85.0511, lat))
    x = lon * _MERCATOR_WORLD / 360.0
    y = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * (_MERCATOR_WORLD / (2 * math.pi))
    metres_per_px = _MERCATOR_WORLD / (_MAPLIBRE_TILE * 2**zoom)
    half_w, half_h = width_px * metres_per_px / 2, height_px * metres_per_px / 2
    return x - half_w, y - half_h, x + half_w, y + half_h


def view_for_extent(extent: tuple[float, float, float, float], width_px: int) -> tuple[tuple[float, float], float]:
    """Inverse of ``extent_for_view``: ``((lon, lat), zoom)`` of an EPSG:3857 extent shown in a canvas ``width_px`` wide."""
    xmin, ymin, xmax, ymax = extent
    x, y = (xmin + xmax) / 2, (ymin + ymax) / 2
    lon = x * 360.0 / _MERCATOR_WORLD
    lat = math.degrees(2 * math.atan(math.exp(y * 2 * math.pi / _MERCATOR_WORLD)) - math.pi / 2)
    metres_per_px = (xmax - xmin) / max(width_px, 1)
    zoom = math.log2(_MERCATOR_WORLD / (_MAPLIBRE_TILE * metres_per_px)) if metres_per_px > 0 else 0.0
    return (lon, lat), max(0.0, min(22.0, zoom))


# ---------------------------------------------------------------- QGIS source strings


def xyz_source(ogc: dict[str, Any]) -> str:
    """The QGIS ``wms`` provider URI for an XYZ/TMS layer (``{-y}`` flips a TMS template)."""
    template = (ogc.get("tiles") or [ogc.get("url") or ""])[0]
    if str(ogc.get("serviceType")).upper() == "TMS" or ogc.get("scheme") == "tms":
        template = template.replace("{y}", "{-y}")
    zmax = int(ogc.get("maxZoom") or 19)
    zmin = int(ogc.get("minZoom") or 0)
    return f"type=xyz&url={quote(template, safe=':/{}?=&')}&zmax={zmax}&zmin={zmin}"


def wms_source(ogc: dict[str, Any]) -> str:
    fmt = ogc.get("format") or "image/png"
    crs = ogc.get("srs") or "EPSG:3857"
    layer, style = ogc.get("layerName") or "", ogc.get("style") or ""
    url = quote(str(ogc.get("url") or ""), safe=":/?=&")
    return (
        f"contextualWMSLegend=0&crs={crs}&dpiMode=7&format={fmt}&layers={quote(layer)}&styles={quote(style)}&url={url}"
    )


def wmts_source(ogc: dict[str, Any]) -> str:
    fmt = ogc.get("format") or "image/png"
    matrix = ogc.get("tileMatrixSet") or "EPSG:3857"
    layer, style = ogc.get("layerName") or "", ogc.get("style") or "default"
    url = quote(str(ogc.get("url") or ""), safe=":/?=&")
    return (
        f"contextualWMSLegend=0&crs=EPSG:3857&dpiMode=7&format={fmt}&layers={quote(layer)}"
        f"&styles={quote(style)}&tileMatrixSet={quote(matrix)}&url={url}"
    )


def wfs_source(ogc: dict[str, Any]) -> str:
    url = str(ogc.get("url") or "")
    layer = str(ogc.get("layerName") or "")
    version = ogc.get("version") or "auto"
    return f"pagingEnabled='enabled' typename='{layer}' url='{url}' version='{version}'"


_HEX = re.compile(r"^#[0-9a-fA-F]{3,8}$")


def color_or(value: Any, default: str) -> str:
    """``value`` when it looks like a CSS hex or rgb()/rgba() colour, else ``default``."""
    if isinstance(value, str) and (_HEX.match(value) or value.startswith(("rgb(", "rgba("))):
        return value
    return default


# ---------------------------------------------------------------- writing


def layer_entry(layer: MapLayer, dataset_url: str | None = None) -> dict[str, Any]:
    """The saved form of one layer. Hosted datasets are referenced (``assetId`` + tile URL), not copied."""
    entry: dict[str, Any] = {
        "id": layer.id,
        "name": layer.name,
        "itemType": "vector",
        "geometryType": layer.geometry_type,
        "visible": layer.visible,
        "opacity": layer.opacity,
        "style": {**DEFAULT_STYLE, **layer.style},
    }
    if layer.asset_id:
        entry.update(
            sourceType="vector",
            assetId=layer.asset_id,
            isUserDataset=True,
            tileUrl=dataset_url or f"/api/tiles/{layer.asset_id}/{{z}}/{{x}}/{{y}}.pbf",
            sourceLayer="features",
        )
    else:
        entry.update(sourceType="geojson", data=layer.data)
    if layer.renderer:
        entry["renderer"] = layer.renderer
    if layer.labels:
        entry["labels"] = layer.labels
    return entry


def build_config(
    title: str,
    description: str,
    basemap_id: str,
    center: tuple[float, float],
    zoom: float,
    layers: list[MapLayer],
) -> dict[str, Any]:
    """``config`` for a new map asset. ``layers`` are bottom first (QGIS order); Map Studio stores top first."""
    return {
        "title": title,
        "description": description,
        "version": MAP_VERSION,
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "basemapId": basemap_id,
        "center": [round(center[0], 6), round(center[1], 6)],
        "zoom": round(zoom, 2),
        "pitch": 0,
        "bearing": 0,
        "layers": [layer_entry(layer) for layer in reversed(layers)],
    }


def basemap_id_for_source(source: str) -> str | None:
    """The Map Studio basemap id matching an XYZ layer's source, or None."""
    lowered = source.lower()
    for basemap_id, (_name, url) in BASEMAP_XYZ.items():
        host = url.split("/")[2]
        if host in lowered:
            return basemap_id
    return None


_PLACEHOLDER = re.compile(r"\{([^{}]+)\}")


def label_expression(template: str) -> str:
    """A QGIS expression for a Map Studio label template (``"{nama}\\n{kapasitas} L"``)."""
    parts: list[str] = []
    position = 0
    for match in _PLACEHOLDER.finditer(template):
        if match.start() > position:
            parts.append(_literal(template[position : match.start()]))
        parts.append(f"coalesce(to_string(\"{match.group(1).strip()}\"), '')")
        position = match.end()
    if position < len(template):
        parts.append(_literal(template[position:]))
    return " || ".join(parts) or "''"


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''").replace("\\n", "'||char(10)||'").replace("\n", "'||char(10)||'") + "'"
