"""QGIS Browser items: GeoHub > connection > Konten Saya / Dibagikan ke saya / Organisasi.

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
)

from geohub_client import ApiError, GeoHubClient

from ..network import make_client
from ..settings import Connection, load_connections

ROOT_PATH = "geohub:"
OGC_PROVIDER = "OAPIF"


def ogc_layer_uri(base_url: str, asset_id: str, authcfg: str) -> str:
    return f"url='{base_url.rstrip('/')}/ogc' typename='{asset_id}' authcfg='{authcfg}'"


def is_table(asset: dict) -> bool:
    return (asset.get("config") or {}).get("kind") == "table"


def add_dataset_to_map(connection: Connection, asset: dict) -> QgsVectorLayer | None:
    """Add ``asset`` as a read-only OAPIF layer; return it, or None when it could not be loaded."""
    uri = ogc_layer_uri(connection.base_url, asset["id"], connection.authcfg)
    layer = QgsVectorLayer(uri, asset.get("title") or asset["id"], OGC_PROVIDER)
    if not layer.isValid():
        return None
    QgsProject.instance().addMapLayer(layer)
    return layer


def _error_text(exc: Exception) -> str:
    if isinstance(exc, ApiError):
        return f"Gagal memuat dari GeoHub ({exc.status}): {exc.message}" if exc.status else f"Gagal terhubung: {exc.message}"
    return f"Gagal memuat dari GeoHub: {exc}"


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
        self.setToolTip(connection.base_url)

    def createChildren(self):  # noqa: N802 - QGIS API
        base = self.path()
        return [
            MyContentItem(self, "Konten Saya", f"{base}/mine", self.connection),
            AssetListItem(self, "Dibagikan ke saya", f"{base}/shared", self.connection, {"shared_with_me": True}),
            OrganizationItem(self, "Organisasi", f"{base}/org", self.connection),
        ]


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
        for asset in sorted(assets, key=lambda a: (a.get("title") or "").lower()):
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


class OrganizationItem(_ListingItem):
    """Datasets published to the organisation (or public) by other users."""

    def fetch_children(self):
        client = self.client()
        me_id = (client.me() or {}).get("id")
        assets = [a for a in client.assets() if a.get("access") in ("org", "public") and a.get("owner_id") != me_id]
        return self.dataset_items(assets)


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
        self.setToolTip("Tabel tanpa geometri (hanya bisa di-clone)")
        self.setState(Qgis.BrowserItemState.Populated)
