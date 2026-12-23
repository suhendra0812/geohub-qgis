"""QGIS Browser providers: the data item provider and the context-menu GUI provider."""

from __future__ import annotations

from collections.abc import Callable

from qgis.core import Qgis, QgsDataItemProvider, QgsMimeDataUtils, QgsProject, QgsVectorLayer
from qgis.gui import QgsDataItemGuiProvider
from qgis.PyQt import sip
from qgis.PyQt.QtWidgets import QAction, QMessageBox

from ..i18n import tx
from ..layer_source import prefer_tiles
from ..settings import Connection, remove_connection, sign_out
from .items import (
    ConnectionItem,
    DatasetLayerItem,
    GeoHubRootItem,
    MapItem,
    MapListItem,
    MyContentItem,
    TableItem,
    add_dataset_to_map,
)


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

    ``open_connect_dialog(existing)`` adds a connection (``existing`` None) or
    signs one in again; ``actions`` is the plugin's ``ItemActions`` (item menus
    stay disabled while it is unset).
    """

    def __init__(self, iface, open_connect_dialog: Callable[[Connection | None], None]):
        super().__init__()
        self.iface = iface
        self.open_connect_dialog = open_connect_dialog
        self.actions = None
        self.open_search: Callable[[], None] | None = None
        # (layer or None, connection) -> None: the *Publikasikan layer* dialog; layers dropped on *Konten Saya* go here.
        self.publish: Callable[[object, Connection], None] | None = None
        self.publish_map: Callable[[Connection], None] | None = None

    def name(self):
        return "GeoHub"

    def populateContextMenu(self, item, menu, selectedItems, context):  # noqa: N802 - QGIS API
        if isinstance(item, GeoHubRootItem):
            self._add(menu, tx("Hubungkan…", 'Connect…'), lambda: self.open_connect_dialog(None))
            if self.open_search is not None:
                self._add(menu, tx("Cari di GeoHub…", 'Search GeoHub…'), self.open_search)
        elif isinstance(item, MyContentItem):
            if self.publish is not None:
                self._add(menu, tx("Publikasikan layer…", 'Publish layer…'), lambda: self.publish(None, item.connection))
        elif isinstance(item, MapListItem):
            if self.publish_map is not None:
                self._add(menu, tx("Simpan proyek sebagai peta…", 'Save project as map…'), lambda: self.publish_map(item.connection))
        elif isinstance(item, ConnectionItem):
            if item.signed_in:
                self._add(menu, tx("Muat ulang", 'Refresh'), item.refresh)
                self._add(menu, tx("Keluar", 'Sign out'), lambda: self._sign_out(item))
            else:
                self._add(menu, tx("Masuk…", 'Sign in…'), lambda: self.open_connect_dialog(item.connection))
            self._add(menu, tx("Hapus koneksi", 'Remove connection'), lambda: self._remove_connection(item))
        elif isinstance(item, (DatasetLayerItem, TableItem, MapItem)):
            self._item_menu(item, menu)

    def acceptDrop(self, item, context):  # noqa: N802 - QGIS API
        return isinstance(item, MyContentItem) and self.publish is not None

    def handleDrop(self, item, context, data, action):  # noqa: N802 - QGIS API
        """Layers dragged onto *Konten Saya* open the publish dialog, one per vector layer."""
        if not self.acceptDrop(item, context):
            return False
        handled = False
        for uri in QgsMimeDataUtils.decodeUriList(data):
            if uri.layerType != "vector":
                continue
            layer = QgsProject.instance().mapLayer(uri.layerId) if uri.layerId else None
            if layer is None:
                layer = QgsVectorLayer(uri.uri, uri.name, uri.providerKey)
            if layer.isValid():
                self.publish(layer, item.connection)
                handled = True
        return handled

    def handleDoubleClick(self, item, context):  # noqa: N802 - QGIS API
        if isinstance(item, DatasetLayerItem):
            self._add_to_map(item)
            return True
        if isinstance(item, MapItem):
            if self.actions is not None:
                self.actions.open_map(item.connection, item.asset)
            return True
        return isinstance(item, TableItem)

    # ------------------------------------------------------------ actions

    def _add(self, menu, text: str, slot) -> QAction:
        action = QAction(text, menu)
        action.triggered.connect(lambda _checked=False: slot())
        menu.addAction(action)
        return action

    def _item_menu(self, item, menu) -> None:
        actions, connection, asset = self.actions, item.connection, item.asset
        entries = []
        if isinstance(item, MapItem) and actions is not None:
            entries.append((tx("Buka peta di QGIS", 'Open map in QGIS'), lambda: actions.open_map(connection, asset)))
        if isinstance(item, DatasetLayerItem):
            tiles = prefer_tiles(asset)
            entries.append((tx("Tambahkan ke peta", 'Add to map'), lambda: self._add_to_map(item)))
            entries.append(
                (
                    tx("Tambahkan sebagai layer fitur (semua fitur)", 'Add as feature layer (all features)') if tiles else tx("Tambahkan sebagai vector tile", 'Add as vector tiles'),
                    lambda: self._add_to_map(item, tiles=not tiles),
                )
            )
        if actions is not None:
            entries += [
                *(
                    [(tx("Clone untuk edit…", 'Clone for editing…'), lambda: actions.clone(connection, asset))]
                    if not isinstance(item, MapItem)
                    else []
                ),
                (tx("Properti…", 'Properties…'), lambda: actions.properties(connection, asset["id"])),
                (tx("Berbagi…", 'Share…'), lambda: actions.sharing(connection, asset["id"])),
                (tx("Buka di portal", 'Open in portal'), lambda: actions.open_in_portal(connection, asset["id"])),
            ]
        for text, slot in entries:
            self._add(menu, text, slot)

    def _add_to_map(self, item: DatasetLayerItem, tiles: bool | None = None) -> None:
        if add_dataset_to_map(item.connection, item.asset, tiles) is None:
            self.iface.messageBar().pushCritical(
                "GeoHub", tx(f'Layer "{item.name()}" tidak dapat dimuat dari {item.connection.base_url}/ogc.', f"Layer \"{item.name()}\" could not be loaded from {item.connection.base_url}/ogc.")
            )

    def _sign_out(self, item: ConnectionItem) -> None:
        answer = QMessageBox.question(
            self.iface.mainWindow(),
            tx("Keluar", 'Sign out'),
            tx(
f'Keluar dari "{item.connection.name}"? API key-nya dihapus dari Auth Manager QGIS; '
            "nama dan URL koneksi tetap disimpan. Layer GeoHub di proyek tidak bisa dimuat sampai Anda masuk lagi.\n\n"
            "API key itu sendiri tetap berlaku di portal; cabut di pengaturan akun GeoHub bila tidak dipakai lagi."
, f"Sign out of \"{item.connection.name}\"? Its API key is removed from the QGIS Auth Manager; the connection name and URL are kept. GeoHub layers in the project cannot load until you sign in again.\n\nThe API key itself stays valid in the portal; revoke it in your GeoHub account settings if you no longer use it."),
        )
        if answer == QMessageBox.StandardButton.Yes:
            item.connection = sign_out(item.connection.name) or item.connection
            item.refresh()

    def _remove_connection(self, item: ConnectionItem) -> None:
        answer = QMessageBox.question(
            self.iface.mainWindow(),
            tx("Hapus koneksi", 'Remove connection'),
            tx(f'Hapus koneksi "{item.connection.name}" beserta API key-nya dari Auth Manager?', f"Remove connection \"{item.connection.name}\" and its API key from the Auth Manager?"),
        )
        if answer == QMessageBox.StandardButton.Yes:
            remove_connection(item.connection.name)
            parent = item.parent()
            if parent is not None:
                parent.refresh()
