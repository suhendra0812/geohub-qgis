"""GeoHub layers in the current project: find them and point them at a new API key."""

from __future__ import annotations

from qgis.core import QgsApplication, QgsMapLayer, QgsProject

from .layer_source import OGC_PROVIDER, TILE_PROVIDER, LayerTarget, match_layer, with_authcfg
from .settings import Connection, get_connection, load_connections

GEOHUB_PROVIDERS = (OGC_PROVIDER, TILE_PROVIDER)


def layer_target(layer: QgsMapLayer | None) -> tuple[Connection, LayerTarget] | None:
    """The connection and dataset behind a GeoHub feature or vector tile layer, else None."""
    if layer is None or layer.providerType() not in GEOHUB_PROVIDERS:
        return None
    connections = load_connections()
    target = match_layer(layer.source(), [(c.name, c.base_url) for c in connections])
    if target is None:
        return None
    connection = get_connection(target.connection)
    return (connection, target) if connection is not None else None


def rekey_project_layers(connection: Connection, previous_authcfg: str = "") -> int:
    """Point the connection's layers at its current ``authcfg``; return how many changed.

    A layer is re-keyed when its key is the connection's previous one, or a
    config the Auth Manager no longer has (left behind by *Keluar*). Layers of
    another connection to the same portal, with a key that still exists, stay.
    """
    if not connection.authcfg:
        return 0
    known = set(QgsApplication.authManager().configIds())
    changed = 0
    for layer in QgsProject.instance().mapLayers().values():
        if layer.providerType() not in GEOHUB_PROVIDERS:
            continue
        target = match_layer(layer.source(), [(connection.name, connection.base_url)])
        if target is None or target.authcfg == connection.authcfg:
            continue
        if target.authcfg and target.authcfg != previous_authcfg and target.authcfg in known:
            continue
        layer.setDataSource(with_authcfg(layer.source(), connection.authcfg), layer.name(), layer.providerType())
        layer.triggerRepaint()
        changed += 1
    return changed
