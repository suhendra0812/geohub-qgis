"""QGIS Browser provider: GeoHub > connection > Konten Saya / Dibagikan ke saya / Organisasi.

Item population runs in QGIS's browser worker threads, so the blocking
client calls here never block the UI.
"""

from __future__ import annotations

from typing import Callable

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsDataCollectionItem,
    QgsDataItem,
    QgsDataItemProvider,
    QgsErrorItem,
    QgsLayerItem,
    QgsProject,
    QgsVectorLayer,
)
from qgis.gui import QgsDataItemGuiProvider
from qgis.PyQt import sip
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import QMessageBox

from .client import ApiError, GeoHubClient
from .connection import Connection, load_connections, remove_connection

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
        return GeoHubClient(self.connection.base_url, self.connection.authcfg)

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


# ---------------------------------------------------------------- providers


class GeoHubDataItemProvider(QgsDataItemProvider):
    def __init__(self):
        super().__init__()
        self._roots: list[GeoHubRootItem] = []

    def name(self):
        return "GeoHub"

    def dataProviderKey(self):  # noqa: N802 - QGIS API
        return "GeoHub"

    def capabilities(self):
        return Qgis.DataItemProviderCapability.NetworkSources

    def createDataItem(self, path, parentItem):  # noqa: N802 - QGIS API
        if path:
            return None
        root = GeoHubRootItem(parentItem)
        self._roots = [r for r in self._roots if not sip.isdeleted(r)] + [root]
        return root

    def refresh(self) -> None:
        """Reload the connection list in every browser showing GeoHub."""
        self._roots = [r for r in self._roots if not sip.isdeleted(r)]
        for root in self._roots:
            root.refresh()


class GeoHubGuiProvider(QgsDataItemGuiProvider):
    """Context menus for GeoHub browser items.

    ``clone_handler`` is the callable ``(connection, asset) -> None`` behind
    *Clone untuk edit…* (the plugin sets it to ``dialogs.start_clone``); the
    action is disabled while it is unset.
    """

    def __init__(self, iface, open_connect_dialog: Callable[[], None]):
        super().__init__()
        self.iface = iface
        self.open_connect_dialog = open_connect_dialog
        self.clone_handler: Callable[[Connection, dict], None] | None = None

    def name(self):
        return "GeoHub"

    def populateContextMenu(self, item, menu, selectedItems, context):  # noqa: N802 - QGIS API
        if isinstance(item, GeoHubRootItem):
            self._add(menu, "Hubungkan…", self.open_connect_dialog)
        elif isinstance(item, ConnectionItem):
            self._add(menu, "Muat ulang", item.refresh)
            self._add(menu, "Hapus koneksi", lambda: self._remove_connection(item))
        elif isinstance(item, (DatasetLayerItem, TableItem)):
            if isinstance(item, DatasetLayerItem):
                self._add(menu, "Tambahkan ke peta", lambda: self._add_to_map(item))
            clone = self._add(menu, "Clone untuk edit…", lambda: self._clone(item))
            clone.setEnabled(self.clone_handler is not None)

    def handleDoubleClick(self, item, context):  # noqa: N802 - QGIS API
        if isinstance(item, DatasetLayerItem):
            self._add_to_map(item)
            return True
        return isinstance(item, TableItem)

    # ------------------------------------------------------------ actions

    def _add(self, menu, text: str, slot) -> QAction:
        action = QAction(text, menu)
        action.triggered.connect(lambda _checked=False: slot())
        menu.addAction(action)
        return action

    def _add_to_map(self, item: DatasetLayerItem) -> None:
        if add_dataset_to_map(item.connection, item.asset) is None:
            self.iface.messageBar().pushCritical(
                "GeoHub", f"Layer \"{item.name()}\" tidak dapat dimuat dari {item.connection.base_url}/ogc."
            )

    def _clone(self, item) -> None:
        if self.clone_handler is not None:
            self.clone_handler(item.connection, item.asset)

    def _remove_connection(self, item: ConnectionItem) -> None:
        answer = QMessageBox.question(
            self.iface.mainWindow(),
            "Hapus koneksi",
            f"Hapus koneksi \"{item.connection.name}\" beserta API key-nya dari Auth Manager?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            remove_connection(item.connection.name)
            parent = item.parent()
            if parent is not None:
                parent.refresh()
