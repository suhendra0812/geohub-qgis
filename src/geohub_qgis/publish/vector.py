"""Publish a QGIS vector layer as a new GeoHub dataset.

``prepare_source`` runs on the main thread (it reads the layer); ``publish_vector``
runs in a background task: it creates the dataset, then sends the features as
sync ``upsert`` ops in batches, so a big layer is neither held in one request
nor lost when the connection drops halfway (the dataset keeps what arrived).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeatureRequest,
    QgsFeedback,
    QgsGeometry,
    QgsProject,
    QgsVariantUtils,
    QgsVectorLayer,
    QgsVectorLayerFeatureSource,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QDate, QDateTime, Qt

from geohub_client import GeoHubClient

from ..edit.push import classify
from ..i18n import tx
from ..qgis_compat import field_type_id
from .schema import (
    batch_ops,
    dataset_config,
    field_kind,
    geometry_type_from_wkb,
    json_value,
    safe_field_names,
    to_multi_type,
    upsert_op,
)

WGS84 = "EPSG:4326"
COORDINATE_PRECISION = 7


@dataclass(frozen=True)
class Column:
    index: int  # field index in the layer
    name: str  # GeoHub column name
    alias: str
    kind: str


@dataclass
class PublishSource:
    """Everything the worker needs from the layer, read on the main thread."""

    source: QgsVectorLayerFeatureSource
    transform: QgsCoordinateTransform
    geometry_type: str
    columns: list[Column]
    skipped_fields: list[str]
    feature_count: int
    selected_ids: list[int] | None


@dataclass
class PublishResult:
    asset: dict[str, Any]
    sent: int = 0
    skipped_geometry: int = 0
    rejected: list[tuple[str, str]] = field(default_factory=list)
    canceled: bool = False


def prepare_source(layer: QgsVectorLayer, selected_only: bool = False) -> PublishSource:
    """Read what publishing ``layer`` needs. Raises ValueError for a layer that cannot be published."""
    if not layer.isValid():
        raise ValueError(tx("Layer tidak valid.", 'The layer is not valid.'))
    geometry_type = geometry_type_from_wkb(QgsWkbTypes.displayString(layer.wkbType()))
    if not layer.crs().isValid():
        raise ValueError(tx("Layer tidak punya CRS; atur CRS-nya dulu.", 'The layer has no CRS; set it first.'))
    fields = layer.fields()
    usable = [(i, f) for i, f in enumerate(fields) if field_kind(field_type_id(f)) is not None]
    skipped = [f.name() for f in fields if field_kind(field_type_id(f)) is None]
    names = safe_field_names(f.name() for _i, f in usable)
    columns = [
        Column(i, name, f.alias() or f.name(), field_kind(field_type_id(f)) or "text")
        for (i, f), name in zip(usable, names, strict=True)
    ]
    selected = list(layer.selectedFeatureIds()) if selected_only else None
    if selected_only and not selected:
        raise ValueError(tx("Tidak ada fitur terpilih di layer ini.", 'No features are selected in this layer.'))
    transform = QgsCoordinateTransform(layer.crs(), QgsCoordinateReferenceSystem(WGS84), QgsProject.instance().transformContext())
    count = len(selected) if selected is not None else max(layer.featureCount(), 0)
    return PublishSource(QgsVectorLayerFeatureSource(layer), transform, geometry_type, columns, skipped, count, selected)


def _value(kind: str, value: Any) -> Any:
    if QgsVariantUtils.isNull(value):
        return None
    if isinstance(value, QDateTime):
        return value.toString(Qt.DateFormat.ISODate)
    if isinstance(value, QDate):
        return value.toString("yyyy-MM-dd")
    return json_value(kind, value)


def _geometry(feature, source: PublishSource) -> dict | None:
    if not feature.hasGeometry():
        return None
    geometry = QgsGeometry(feature.geometry())
    if geometry.transform(source.transform) != Qgis.GeometryOperationResult.Success:
        return None
    absolute = geometry.get()
    absolute.dropZValue()
    absolute.dropMValue()
    return to_multi_type(json.loads(geometry.asJson(COORDINATE_PRECISION)), source.geometry_type)



def feature_ops(source: PublishSource, counter: dict[str, int]) -> Iterator[dict]:
    """One create op per feature; ``counter['skipped']`` counts features whose geometry cannot be sent."""
    request = QgsFeatureRequest()
    request.setSubsetOfAttributes([c.index for c in source.columns])
    if source.selected_ids is not None:
        request.setFilterFids(source.selected_ids)
    for feature in source.source.getFeatures(request):
        geometry = _geometry(feature, source)
        if feature.hasGeometry() and geometry is None:
            counter["skipped"] += 1
            continue
        yield upsert_op({c.name: _value(c.kind, feature.attribute(c.index)) for c in source.columns}, geometry)


def publish_vector(
    client: GeoHubClient, source: PublishSource, details: dict[str, Any], feedback: QgsFeedback
) -> PublishResult:
    """Create the dataset and upload the features. ``details``: title, description, access, folder."""
    config = dataset_config(source.geometry_type, [(c.name, c.alias, c.kind) for c in source.columns])
    asset = client.create_asset(
        details["title"],
        config,
        description=details.get("description") or None,
        access=details.get("access") or "private",
        folder=details.get("folder") or None,
    )
    result = PublishResult(asset)
    counter = {"skipped": 0}
    total = max(source.feature_count, 1)
    for batch in batch_ops(feature_ops(source, counter)):
        if feedback.isCanceled():
            result.canceled = True
            break
        outcome = classify(client.push(asset["id"], batch).get("results", []))
        result.sent += len(outcome.accepted)
        result.rejected += [(feature_id, message or status) for feature_id, status, message in outcome.rejected]
        result.rejected += [(feature_id, tx("konflik", "conflict")) for feature_id, _server in outcome.conflicts]
        feedback.setProgress(min(100.0, 100.0 * (result.sent + len(result.rejected)) / total))
    result.skipped_geometry = counter["skipped"]
    if result.canceled:
        raise PublishCanceled(result)
    return result


class PublishCanceled(Exception):  # noqa: N818 - mirrors CloneCanceled
    """The user stopped the upload; ``result`` says what already reached the portal."""

    def __init__(self, result: PublishResult):
        super().__init__("dibatalkan")
        self.result = result
