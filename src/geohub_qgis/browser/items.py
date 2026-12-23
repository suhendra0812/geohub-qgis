"""QGIS Browser items: GeoHub > connection > Konten Saya / Dibagikan ke saya / Favorit / Organisasi / Publik.

Item population runs in QGIS's browser worker threads, so the blocking
client calls here never block the UI.
"""

from __future__ import annotations

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsDataCollectionItem,
    QgsDataItem,
    QgsErrorItem,
    QgsLayerItem,
    QgsProject,
    QgsVectorLayer,
    QgsVectorTileBasicRenderer,
    QgsVectorTileLayer,
)
from qgis.PyQt.QtGui import QColor

from geohub_client import ApiError, GeoHubClient

from ..i18n import tx
from ..item_info import is_table
from ..layer_source import OGC_PROVIDER, ogc_layer_uri, prefer_tiles, vector_tile_uri
from ..network import make_client
from ..settings import Connection, load_connections
from .buckets import ACCESS_BUCKETS, SERVER_BUCKETS, others_with_access, sort_by_title

ROOT_PATH = "geohub:"
SIGNED_OUT = tx("Belum masuk. Klik kanan koneksi > Masuk…", 'Signed out. Right-click the connection > Sign in…')


def tile_renderer(
    fill: QColor | None = None, stroke: QColor | None = None, point: QColor | None = None
) -> QgsVectorTileBasicRenderer:
    """A plain style for every geometry type: GeoHub's tiles carry one layer, ``features``."""
    fill = fill or QColor(77, 140, 190, 110)
    stroke = stroke or QColor(30, 80, 130)
    point = point or QColor(214, 96, 77)
    renderer = QgsVectorTileBasicRenderer()
    renderer.setStyles(QgsVectorTileBasicRenderer.simpleStyle(fill, stroke, 0.4, stroke, 0.6, point, QColor(255, 255, 255), 2.0))
    return renderer


def make_dataset_layer(connection: Connection, asset: dict, tiles: bool | None = None, name: str | None = None):
    """A layer for ``asset`` (not yet in the project), or None when it could not be loaded.

    ``tiles`` None picks by size: large datasets open as vector tiles (fast,
    display only), the rest as read-only OAPIF feature layers (attribute table
    and selection work). ``True``/``False`` force one form.
    """
    name = name or asset.get("title") or asset["id"]
    if tiles is None:
        tiles = prefer_tiles(asset)
    if tiles:
        layer = QgsVectorTileLayer(vector_tile_uri(connection.base_url, asset["id"], connection.authcfg), name)
        if layer.isValid():
            layer.setRenderer(tile_renderer())
    else:
        layer = QgsVectorLayer(ogc_layer_uri(connection.base_url, asset["id"], connection.authcfg), name, OGC_PROVIDER)
    return layer if layer.isValid() else None


def add_dataset_to_map(connection: Connection, asset: dict, tiles: bool | None = None):
    """Add ``asset`` to the project; return the layer, or None when it could not be loaded."""
    layer = make_dataset_layer(connection, asset, tiles)
    if layer is not None:
        QgsProject.instance().addMapLayer(layer)
    return layer


def _error_text(exc: Exception) -> str:
    if isinstance(exc, ApiError):
        return tx(f"Gagal memuat dari GeoHub ({exc.status}): {exc.message}", f"Failed to load from GeoHub ({exc.status}): {exc.message}") if exc.status else tx(f"Gagal terhubung: {exc.message}", f"Failed to connect: {exc.message}")
    return tx(f"Gagal memuat dari GeoHub: {exc}", f"Failed to load from GeoHub: {exc}")


# ---------------------------------------------------------------- items


class GeoHubRootItem(QgsDataCollectionItem):
    def __init__(self, parent):
        super().__init__(parent, "GeoHub", ROOT_PATH, "GeoHub")
        self.setIcon(QgsApplication.getThemeIcon("/mIconCloud.svg"))

    def createChildren(self):  # noqa: N802 - QGIS API
        return [ConnectionItem(self, c) for c in load_connections()]


class ConnectionItem(QgsDataCollectionItem):
    def __init__(self, parent, connection: Connection):
        super().__init__(parent, connection.name, f"{ROOT_PATH}/{connection.name}", "GeoHub")
        self.connection = connection
        self.setIcon(QgsApplication.getThemeIcon("/mIconConnect.svg"))
        self.setToolTip(connection.base_url if connection.authcfg else tx(f"{connection.base_url} (belum masuk)", f"{connection.base_url} (signed out)"))

    @property
    def signed_in(self) -> bool:
        return bool(self.connection.authcfg)

    def createChildren(self):  # noqa: N802 - QGIS API
        base = self.path()
        if not self.signed_in:
            return [QgsErrorItem(self, SIGNED_OUT, f"{base}/signed-out")]
        children: list[QgsDataItem] = [MyContentItem(self, tx("Konten Saya", 'My Content'), f"{base}/mine", self.connection)]
        children += [
            AssetListItem(self, label, f"{base}/{segment}", self.connection, filters)
            for segment, label, filters in SERVER_BUCKETS
        ]

        children += [
            AccessBucketItem(self, label, f"{base}/{segment}", self.connection, access)
            for segment, label, access in ACCESS_BUCKETS
        ]
        children.append(MapListItem(self, tx("Peta", 'Maps'), f"{base}/maps", self.connection))
        return children


class _ListingItem(QgsDataCollectionItem):
    """A node whose children come from the API; errors become a QgsErrorItem."""

    def __init__(self, parent, name: str, path: str, connection: Connection):
        super().__init__(parent, name, path, "GeoHub")
        self.connection = connection
        self.setIcon(QgsApplication.getThemeIcon("/mIconFolder.svg"))

    def client(self) -> GeoHubClient:
        return make_client(self.connection.base_url, self.connection.authcfg)

    def createChildren(self):  # noqa: N802 - QGIS API
        try:
            return self.fetch_children()
        except Exception as exc:  # noqa: BLE001 - shown in the browser, never raised into QGIS
            return [QgsErrorItem(self, _error_text(exc), f"{self.path()}/error")]

    def fetch_children(self) -> list[QgsDataItem]:
        raise NotImplementedError

    def dataset_items(self, assets: list[dict]) -> list[QgsDataItem]:
        items: list[QgsDataItem] = []
        for asset in sort_by_title(assets):
            path = f"{self.path()}/{asset['id']}"
            if is_table(asset):
                items.append(TableItem(self, asset, path, self.connection))
            else:
                items.append(DatasetLayerItem(self, asset, path, self.connection))
        return items


class AssetListItem(_ListingItem):
    def __init__(self, parent, name: str, path: str, connection: Connection, filters: dict):
        super().__init__(parent, name, path, connection)
        self.filters = filters

    def fetch_children(self):
        return self.dataset_items(self.client().assets(**self.filters))


class MyContentItem(_ListingItem):
    def fetch_children(self):
        client = self.client()
        folders = [
            AssetListItem(self, f["title"], f"{self.path()}/folder/{f['id']}", self.connection, {"folder": f["id"]})
            for f in client.folders()
        ]
        return folders + self.dataset_items(client.assets(folder="root"))


class AccessBucketItem(_ListingItem):
    """Datasets other users published with one access level (``org`` or ``public``)."""

    def __init__(self, parent, name: str, path: str, connection: Connection, access: str):
        super().__init__(parent, name, path, connection)
        self.access = access

    def fetch_children(self):
        client = self.client()
        me_id = (client.me() or {}).get("id")
        return self.dataset_items(others_with_access(client.assets(), self.access, me_id))


class MapListItem(_ListingItem):
    """Map Studio maps the caller can see; opening one adds its layers to the project."""

    def fetch_children(self):
        maps = self.client().assets(asset_type="map")
        return [MapItem(self, a, f"{self.path()}/{a['id']}", self.connection) for a in sort_by_title(maps)]


class MapItem(QgsDataItem):
    def __init__(self, parent, asset: dict, path: str, connection: Connection):
        super().__init__(Qgis.BrowserItemType.Custom, parent, asset.get("title") or asset["id"], path, "GeoHub")
        self.asset = asset
        self.connection = connection
        self.setIcon(QgsApplication.getThemeIcon("/mActionAddMap.svg"))
        self.setToolTip(asset.get("description") or tx("Peta Map Studio (klik ganda untuk membuka)", 'Map Studio map (double-click to open)'))
        self.setState(Qgis.BrowserItemState.Populated)


class DatasetLayerItem(QgsLayerItem):
    """A dataset with geometry: double-click or drag adds it as an OAPIF layer."""

    def __init__(self, parent, asset: dict, path: str, connection: Connection):
        uri = ogc_layer_uri(connection.base_url, asset["id"], connection.authcfg)
        super().__init__(parent, asset.get("title") or asset["id"], path, uri, Qgis.BrowserLayerType.Vector, OGC_PROVIDER)
        self.asset = asset
        self.connection = connection
        self.setToolTip(asset.get("description") or asset.get("title") or "")


class TableItem(QgsDataItem):
    """A table without geometry: listed, can be cloned, but not viewed via OGC."""

    def __init__(self, parent, asset: dict, path: str, connection: Connection):
        super().__init__(Qgis.BrowserItemType.Custom, parent, asset.get("title") or asset["id"], path, "GeoHub")
        self.asset = asset
        self.connection = connection
        self.setIcon(QgsApplication.getThemeIcon("/mIconTableLayer.svg"))
        self.setToolTip(tx("Tabel tanpa geometri (hanya bisa di-clone)", 'Table without geometry (can only be cloned)'))
        self.setState(Qgis.BrowserItemState.Populated)
