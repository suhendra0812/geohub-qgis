"""Save the QGIS project as a GeoHub Map Studio map.

``collect_project`` reads the project on the main thread (layers, styles, view);
``publish_map`` runs in a background task and creates the ``map`` asset.
GeoHub layers are referenced, small other vector layers are embedded as
GeoJSON, a known basemap is recognised, and everything else is reported as left out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from qgis.core import (
    QgsCategorizedSymbolRenderer,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGraduatedSymbolRenderer,
    QgsMapLayer,
    QgsProject,
    QgsRasterLayer,
    QgsSingleSymbolRenderer,
    QgsVectorLayer,
    QgsVectorTileLayer,
)

from geohub_client import GeoHubClient

from ..i18n import tx
from ..layer_auth import layer_target
from ..offline.clone import layer_clone_path, open_clone
from ..publish.vector import _geometry, _value, prepare_source
from ..settings import Connection
from .model import DEFAULT_BASEMAP, DEFAULT_STYLE, MapLayer, basemap_id_for_source, build_config, view_for_extent

INLINE_LIMIT = 5000  # features embedded as GeoJSON; bigger layers should be published as datasets first
_GEOMETRY_NAMES = {0: "Point", 1: "LineString", 2: "Polygon"}


@dataclass
class MapDraft:
    """What the project becomes: layers bottom first, plus what could not be carried over."""

    basemap_id: str
    center: tuple[float, float]
    zoom: float
    layers: list[MapLayer]
    notes: list[str] = field(default_factory=list)

    @property
    def hosted(self) -> int:
        return sum(1 for layer in self.layers if layer.asset_id)

    @property
    def embedded(self) -> int:
        return len(self.layers) - self.hosted


def _hex(color) -> str:
    return color.name()


def _style_of(layer: QgsVectorLayer, symbol) -> dict[str, Any]:
    """The Map Studio style for one symbol: the colours and widths that exist in both."""
    style = dict(DEFAULT_STYLE)
    if symbol is None or symbol.symbolLayerCount() == 0:
        return style
    inner = symbol.symbolLayer(0)
    kind = layer.geometryType()
    opacity = symbol.opacity()
    if kind == 2:
        fill = inner.fillColor() if hasattr(inner, "fillColor") else symbol.color()
        style.update(fillColor=_hex(fill), fillOpacity=round(fill.alphaF() * opacity, 2))
        if hasattr(inner, "strokeColor"):
            style.update(
                strokeColor=_hex(inner.strokeColor()), strokeWidth=max(round(inner.strokeWidth() / 0.3, 1), 0.5)
            )
    elif kind == 1:
        style.update(strokeColor=_hex(symbol.color()), strokeWidth=max(round(symbol.width() / 0.3, 1), 0.5))
    else:
        style.update(circleColor=_hex(symbol.color()), circleRadius=max(round(symbol.size() / 0.7, 1), 1))
        if hasattr(inner, "strokeColor"):
            style["circleStrokeColor"] = _hex(inner.strokeColor())
    return style


def _renderer_of(layer: QgsVectorLayer) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """``(renderer config, base style)``; classes become Map Studio unique/graduated renderers."""
    renderer = layer.renderer()
    if isinstance(renderer, QgsCategorizedSymbolRenderer) and renderer.classAttribute() in layer.fields().names():
        categories = renderer.categories()  # keep the list: the symbols belong to these copies
        classes = [
            {"value": str(c.value()), "label": c.label() or str(c.value()), "color": _hex(c.symbol().color())}
            for c in categories
            if c.value() not in (None, "") and c.symbol() is not None
        ]
        base = categories[0].symbol() if categories else None
        if classes:
            return {"type": "unique", "field": renderer.classAttribute(), "classes": classes}, _style_of(layer, base)
    if isinstance(renderer, QgsGraduatedSymbolRenderer) and renderer.classAttribute() in layer.fields().names():
        ranges = renderer.ranges()
        breaks = [
            {"min": r.lowerValue(), "max": r.upperValue(), "label": r.label(), "color": _hex(r.symbol().color())}
            for r in ranges
            if r.symbol() is not None
        ]
        base = ranges[0].symbol() if ranges else None
        if breaks:
            return {"type": "graduated", "field": renderer.classAttribute(), "breaks": breaks}, _style_of(layer, base)
    if isinstance(renderer, QgsSingleSymbolRenderer):
        return None, _style_of(layer, renderer.symbol())
    return None, _style_of(layer, None)  # rule-based and other renderers: default style


def _geojson(layer: QgsVectorLayer) -> dict[str, Any]:
    import json

    source = prepare_source(layer)
    features = []
    for feature in source.source.getFeatures():
        geometry = _geometry(feature, source)
        if feature.hasGeometry() and geometry is None:
            continue
        properties = {c.name: _value(c.kind, feature.attribute(c.index)) for c in source.columns}
        features.append({"type": "Feature", "geometry": geometry, "properties": properties})
    return json.loads(json.dumps({"type": "FeatureCollection", "features": features}))


def collect_project(
    connection: Connection, canvas, project: QgsProject | None = None, only_visible: bool = False
) -> MapDraft:
    """Read the project's layers and view. Raises nothing for odd layers: they land in ``notes``."""
    project = project or QgsProject.instance()
    transform = QgsCoordinateTransform(
        canvas.mapSettings().destinationCrs(), QgsCoordinateReferenceSystem("EPSG:3857"), project.transformContext()
    )
    extent = transform.transformBoundingBox(canvas.extent())
    center, zoom = view_for_extent(
        (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()), max(canvas.size().width(), 1)
    )
    root = project.layerTreeRoot()
    draft = MapDraft(DEFAULT_BASEMAP, center, zoom, [])
    seen: set[str] = set()
    basemap: str | None = None
    for node in reversed(root.findLayers()):  # bottom first
        layer: QgsMapLayer | None = node.layer()
        if layer is None:
            continue
        visible = node.isVisible()
        if only_visible and not visible:
            continue
        entry = _layer_entry(layer, connection, draft, seen)
        if entry == "basemap":
            basemap = basemap or basemap_id_for_source(layer.source())
            continue
        if entry is not None:
            entry.visible = visible
            entry.opacity = layer.opacity()
            draft.layers.append(entry)
    if basemap:
        draft.basemap_id = basemap
    else:
        draft.notes.append(tx("tidak ada basemap yang dikenali di proyek; dipakai OpenFreeMap Liberty", 'no known basemap in the project; using OpenFreeMap Liberty'))
    return draft


def _layer_entry(layer: QgsMapLayer, connection: Connection, draft: MapDraft, seen: set[str]):
    """A ``MapLayer``, the string ``"basemap"`` for an XYZ layer that is one, or None (noted in ``draft``)."""
    name = layer.name()
    if isinstance(layer, QgsRasterLayer):
        if layer.providerType() == "wms" and basemap_id_for_source(layer.source()):
            return "basemap"
        draft.notes.append(tx(f"{name}: layer raster belum bisa disimpan ke peta", f"{name}: raster layers cannot be saved to a map yet"))
        return None
    found = layer_target(layer)
    clone_path = layer_clone_path(layer) if isinstance(layer, QgsVectorLayer) else None
    asset_id = None
    if found is not None and found[0].name == connection.name:
        asset_id = found[1].asset_id
    elif clone_path:
        meta = open_clone(clone_path)
        asset_id = meta.asset_id if meta.connection == connection.name else None
    if asset_id:
        if asset_id in seen:
            return None
        seen.add(asset_id)
        kind = _GEOMETRY_NAMES.get(layer.geometryType(), "Polygon") if isinstance(layer, QgsVectorLayer) else "Polygon"
        if isinstance(layer, QgsVectorLayer):
            renderer, style = _renderer_of(layer)
        else:
            renderer, style = None, dict(DEFAULT_STYLE)
        return MapLayer(
            asset_id, name, "dataset", geometry_type=kind, style=style, renderer=renderer, asset_id=asset_id
        )
    if isinstance(layer, QgsVectorTileLayer):
        draft.notes.append(tx(f"{name}: vector tile non-GeoHub tidak bisa disimpan ke peta", f"{name}: non-GeoHub vector tiles cannot be saved to a map"))
        return None
    if isinstance(layer, QgsVectorLayer):
        try:
            geometry_name = _GEOMETRY_NAMES.get(layer.geometryType())
            if geometry_name is None:
                raise ValueError(tx("layer tanpa geometri", 'layer without geometry'))
            if layer.featureCount() > INLINE_LIMIT:
                draft.notes.append(
                    tx(f"{name}: {layer.featureCount()} fitur, terlalu besar untuk ditanam; publikasikan dulu sebagai dataset", f"{name}: {layer.featureCount()} features, too large to embed; publish it as a dataset first")
                )
                return None
            renderer, style = _renderer_of(layer)
            data = _geojson(layer)
        except ValueError as exc:
            draft.notes.append(f"{name}: {exc}")
            return None
        return MapLayer(
            f"qgis-{layer.id()}",
            name,
            "geojson",
            geometry_type=geometry_name,
            style=style,
            renderer=renderer,
            data=data,
        )
    draft.notes.append(tx(f"{name}: jenis layer tidak didukung", f"{name}: unsupported layer type"))
    return None


def publish_map(client: GeoHubClient, draft: MapDraft, details: dict[str, Any]) -> dict[str, Any]:
    """Check the referenced datasets, then create the map asset. Returns ``{"asset": ..., "notes": [...]}``."""
    notes = list(draft.notes)
    layers: list[MapLayer] = []
    for layer in draft.layers:
        if layer.asset_id:
            try:
                asset = client.asset(layer.asset_id)
            except Exception as exc:  # noqa: BLE001 - one unreadable dataset only drops its layer
                notes.append(tx(f"{layer.name}: dataset tidak bisa dibaca ({exc})", f"{layer.name}: the dataset cannot be read ({exc})"))
                continue
            geometry = (asset.get("config") or {}).get("geometry_type") or layer.geometry_type
            layer.geometry_type = str(geometry).replace("Multi", "")
        layers.append(layer)
    if not layers:
        raise ValueError(tx("Tidak ada layer yang bisa disimpan ke peta.", 'No layer can be saved to the map.'))
    config = build_config(
        details["title"], details.get("description") or "", draft.basemap_id, draft.center, draft.zoom, layers
    )
    asset = client.create_asset(
        details["title"],
        config,
        asset_type="map",
        description=details.get("description") or None,
        tags=["map-studio", "peta"],
        access=details.get("access") or "private",
        folder=details.get("folder") or None,
    )
    return {"asset": asset, "notes": notes, "layers": len(layers)}
