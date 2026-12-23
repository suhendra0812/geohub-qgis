"""Open a GeoHub Map Studio map in QGIS: a layer group with the basemap, the layers and their styles.

``fetch_map`` runs in a background task (network only); ``build_map`` runs on
the main thread and puts the layers into the project.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from qgis.core import (
    QgsCategorizedSymbolRenderer,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGraduatedSymbolRenderer,
    QgsPalLayerSettings,
    QgsProject,
    QgsRasterLayer,
    QgsRendererCategory,
    QgsRendererRange,
    QgsSymbol,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
    QgsVectorTileLayer,
)
from qgis.PyQt.QtGui import QColor

from geohub_client import GeoHubClient

from ..browser.items import make_dataset_layer, tile_renderer
from ..i18n import tx
from ..offline.clone import default_clone_folder
from ..settings import Connection
from .model import (
    MapLayer,
    MapSpec,
    basemap_xyz,
    color_or,
    extent_for_view,
    label_expression,
    parse_map,
    wfs_source,
    wms_source,
    wmts_source,
    xyz_source,
)

WEB_MERCATOR = "EPSG:3857"


@dataclass
class FetchedMap:
    spec: MapSpec
    assets: dict[str, dict] = field(default_factory=dict)  # hosted dataset id -> its asset
    problems: dict[str, str] = field(default_factory=dict)  # layer id -> why its dataset could not be read


@dataclass
class OpenedMap:
    group_name: str
    added: int = 0
    notes: list[str] = field(default_factory=list)  # one line per layer or part that was left out


def fetch_map(client: GeoHubClient, asset_id: str) -> FetchedMap:
    """Read the map and the datasets it references (access is checked by the server)."""
    asset = client.asset(asset_id)
    spec = parse_map(asset.get("config") or {}, asset.get("title") or "")
    spec.title = asset.get("title") or spec.title
    fetched = FetchedMap(spec)
    for layer in spec.layers:
        if layer.kind == "dataset" and layer.asset_id and layer.asset_id not in fetched.assets:
            try:
                fetched.assets[layer.asset_id] = client.asset(layer.asset_id)
            except Exception as exc:  # noqa: BLE001 - a dataset the caller cannot read only drops that layer
                fetched.problems[layer.id] = str(exc)
    return fetched


def _color(value: str, default: str, alpha: float = 1.0) -> QColor:
    color = QColor(color_or(value, default))
    if not color.isValid():
        color = QColor(default)
    color.setAlphaF(max(0.0, min(1.0, alpha)) * (color.alphaF() if value and value.startswith("rgba") else 1.0))
    return color


def _symbol(layer: QgsVectorLayer, fill: QColor, stroke: QColor, width: float, radius: float, color: str | None = None):
    symbol = QgsSymbol.defaultSymbol(layer.geometryType())
    if symbol is None:
        return None
    layer_symbol = symbol.symbolLayer(0)
    if symbol.type() == QgsSymbol.SymbolType.Fill:
        layer_symbol.setFillColor(QColor(color) if color else fill)
        layer_symbol.setStrokeColor(stroke)
        layer_symbol.setStrokeWidth(width * 0.3)
    elif symbol.type() == QgsSymbol.SymbolType.Line:
        layer_symbol.setColor(QColor(color) if color else stroke)
        layer_symbol.setWidth(width * 0.3)
    else:
        layer_symbol.setColor(QColor(color) if color else fill)
        layer_symbol.setStrokeColor(stroke)
        layer_symbol.setSize(radius * 0.7)
    return symbol


def style_vector_layer(layer: QgsVectorLayer, spec: MapLayer) -> str:
    """Apply the map's symbology to a feature layer; return a note for what was approximated ("" = all applied)."""
    style = spec.style
    fill = _color(style["fillColor"], "#3388ff", float(style.get("fillOpacity", 0.4)))
    stroke = _color(style["strokeColor"], "#1d4ed8")
    point = _color(style["circleColor"], "#3388ff")
    point_stroke = _color(style["circleStrokeColor"], "#ffffff")
    width, radius = float(style.get("strokeWidth", 2)), float(style.get("circleRadius", 6))
    base_fill = point if layer.geometryType() == 0 else fill  # 0 = point layer
    base_stroke = point_stroke if layer.geometryType() == 0 else stroke
    note = ""
    renderer = spec.renderer or {}
    if renderer.get("type") == "unique" and renderer.get("field") and renderer.get("classes"):
        categories = [
            QgsRendererCategory(
                c["value"],
                _symbol(layer, base_fill, base_stroke, width, radius, c["color"]),
                c.get("label") or str(c["value"]),
            )
            for c in renderer["classes"]
        ]
        layer.setRenderer(QgsCategorizedSymbolRenderer(renderer["field"], categories))
    elif renderer.get("type") == "graduated" and renderer.get("field") and renderer.get("breaks"):
        ranges = [
            QgsRendererRange(
                float(b["min"]),
                float(b["max"]),
                _symbol(layer, base_fill, base_stroke, width, radius, b["color"]),
                b.get("label") or "",
            )
            for b in renderer["breaks"]
            if isinstance(b.get("min"), int | float) and isinstance(b.get("max"), int | float)
        ]
        layer.setRenderer(QgsGraduatedSymbolRenderer(renderer["field"], ranges))
    else:
        symbol = _symbol(layer, base_fill, base_stroke, width, radius)
        if symbol is not None:
            layer.renderer().setSymbol(symbol)
        if renderer.get("type") in ("unique", "graduated"):
            note = tx("simbologi kelas tidak lengkap, dipakai gaya tunggal", 'incomplete class symbology, a single style is used')
    if spec.labels and spec.labels.get("template"):
        settings = QgsPalLayerSettings()
        settings.fieldName = label_expression(str(spec.labels["template"]))
        settings.isExpression = True
        text = QgsTextFormat()
        text.setSize(float(spec.labels.get("size") or 11))
        text.setColor(QColor(color_or(spec.labels.get("color"), "#111111")))
        settings.setFormat(text)
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(True)
    return note


def _geojson_layer(map_id: str, spec: MapLayer) -> QgsVectorLayer:
    """Embedded GeoJSON, saved next to the clones so a project that is saved and reopened still finds it."""
    folder = os.path.join(default_clone_folder(), "maps", re.sub(r"[^\w-]", "_", map_id))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, re.sub(r"[^\w-]", "_", spec.id) + ".geojson")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(spec.data, handle)
    return QgsVectorLayer(path, spec.name, "ogr")


def build_map(
    fetched: FetchedMap, connection: Connection, map_id: str, canvas=None, project: QgsProject | None = None
) -> OpenedMap:
    """Add the map's group to ``project`` and zoom ``canvas`` to its saved view."""
    project = project or QgsProject.instance()
    spec = fetched.spec
    group = project.layerTreeRoot().insertGroup(0, spec.title or tx("Peta GeoHub", 'GeoHub map'))
    opened = OpenedMap(group.name())

    def add(layer, name: str, opacity: float = 1.0, visible: bool = True) -> None:
        layer.setOpacity(opacity)
        project.addMapLayer(layer, False)
        node = group.addLayer(layer)
        node.setItemVisibilityChecked(visible)
        opened.added += 1

    for item in spec.layers:  # Map Studio lists the top layer first, as the layer tree does
        reason = item.note if item.kind == "unsupported" else ""
        layer = None
        if item.kind == "dataset":
            asset = fetched.assets.get(item.asset_id or "")
            if asset is None:
                reason = tx(f"dataset tidak bisa dibaca ({fetched.problems.get(item.id, tx('tidak ditemukan', 'not found'))})", f"the dataset cannot be read ({fetched.problems.get(item.id, tx('tidak ditemukan', 'not found'))})")
            else:
                layer = make_dataset_layer(connection, asset, name=item.name)
                if layer is None:
                    reason = tx("dataset gagal dimuat", 'the dataset failed to load')
        elif item.kind == "geojson":
            layer = _geojson_layer(map_id, item)
            if not layer.isValid():
                layer, reason = None, tx("GeoJSON tidak bisa dibuka", 'the GeoJSON cannot be opened')
        elif item.kind in ("xyz", "wms", "wmts"):
            source = {"xyz": xyz_source, "wms": wms_source, "wmts": wmts_source}[item.kind](item.ogc or {})
            layer = QgsRasterLayer(source, item.name, "wms")
            if not layer.isValid():
                layer, reason = None, tx("layanan peta tidak bisa dibuka", 'the map service cannot be opened')
        elif item.kind == "wfs":
            layer = QgsVectorLayer(wfs_source(item.ogc or {}), item.name, "WFS")
            if not layer.isValid():
                layer, reason = None, tx("layanan WFS tidak bisa dibuka", 'the WFS service cannot be opened')
        if layer is None:
            opened.notes.append(f"{item.name}: {reason or tx('tidak didukung', 'not supported')}")
            continue
        extra = item.note
        if isinstance(layer, QgsVectorLayer):
            extra = "; ".join(n for n in (extra, style_vector_layer(layer, item)) if n)
        elif isinstance(layer, QgsVectorTileLayer):
            style = item.style
            layer.setRenderer(
                tile_renderer(
                    _color(style["fillColor"], "#3388ff", float(style.get("fillOpacity", 0.4))),
                    _color(style["strokeColor"], "#1d4ed8"),
                    _color(style["circleColor"], "#3388ff"),
                )
            )
            if item.renderer and item.renderer.get("type") in ("unique", "graduated"):
                extra = "; ".join(n for n in (extra, tx("simbologi kelas tidak tersedia pada vector tile", 'class symbology is not available on vector tiles')) if n)
        if extra:
            opened.notes.append(f"{item.name}: {extra}")
        add(layer, item.name, item.opacity, item.visible)

    name, url, note = basemap_xyz(spec.basemap_id)
    basemap = QgsRasterLayer(xyz_source({"serviceType": "XYZ", "url": url}), name, "wms")
    if basemap.isValid():
        add(basemap, name)
    if note:
        opened.notes.append(note)
    if canvas is not None and (spec.zoom or spec.center != (0.0, 0.0)):
        _zoom_to_view(canvas, spec)
    return opened


def _zoom_to_view(canvas, spec: MapSpec) -> None:
    from qgis.core import QgsRectangle

    size = canvas.size()
    xmin, ymin, xmax, ymax = extent_for_view(spec.center, spec.zoom, max(size.width(), 1), max(size.height(), 1))
    transform = QgsCoordinateTransform(
        QgsCoordinateReferenceSystem(WEB_MERCATOR),
        canvas.mapSettings().destinationCrs(),
        QgsProject.instance().transformContext(),
    )
    canvas.setExtent(transform.transformBoundingBox(QgsRectangle(xmin, ymin, xmax, ymax)))
    canvas.refresh()
