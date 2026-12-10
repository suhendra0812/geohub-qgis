"""QGIS Browser providers: the data item provider and the context-menu GUI provider."""

from __future__ import annotations

from collections.abc import Callable

from qgis.core import Qgis, QgsDataItemProvider
from qgis.gui import QgsDataItemGuiProvider
from qgis.PyQt import sip
from qgis.PyQt.QtWidgets import QAction, QMessageBox

from ..settings import Connection, remove_connection, sign_out
from .items import ConnectionItem, DatasetLayerItem, GeoHubRootItem, TableItem, add_dataset_to_map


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

    def name(self):
        return "GeoHub"

    def populateContextMenu(self, item, menu, selectedItems, context):  # noqa: N802 - QGIS API
        if isinstance(item, GeoHubRootItem):
            self._add(menu, "Hubungkan…", lambda: self.open_connect_dialog(None))
            if self.open_search is not None:
                self._add(menu, "Cari di GeoHub…", self.open_search)
        elif isinstance(item, ConnectionItem):
            if item.signed_in:
                self._add(menu, "Muat ulang", item.refresh)
                self._add(menu, "Keluar", lambda: self._sign_out(item))
            else:
                self._add(menu, "Masuk…", lambda: self.open_connect_dialog(item.connection))
            self._add(menu, "Hapus koneksi", lambda: self._remove_connection(item))
        elif isinstance(item, (DatasetLayerItem, TableItem)):
            self._item_menu(item, menu)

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

    def _item_menu(self, item, menu) -> None:
        actions, connection, asset = self.actions, item.connection, item.asset
        entries = []
        if isinstance(item, DatasetLayerItem):
            entries.append(("Tambahkan ke peta", lambda: self._add_to_map(item)))
        if actions is not None:
            entries += [
                ("Clone untuk edit…", lambda: actions.clone(connection, asset)),
                ("Properti…", lambda: actions.properties(connection, asset["id"])),
                ("Berbagi…", lambda: actions.sharing(connection, asset["id"])),
                ("Buka di portal", lambda: actions.open_in_portal(connection, asset["id"])),
            ]
        for text, slot in entries:
            self._add(menu, text, slot)

    def _add_to_map(self, item: DatasetLayerItem) -> None:
        if add_dataset_to_map(item.connection, item.asset) is None:
            self.iface.messageBar().pushCritical(
                "GeoHub", f"Layer \"{item.name()}\" tidak dapat dimuat dari {item.connection.base_url}/ogc."
            )

    def _sign_out(self, item: ConnectionItem) -> None:
        answer = QMessageBox.question(
            self.iface.mainWindow(),
            "Keluar",
            f"Keluar dari \"{item.connection.name}\"? API key-nya dihapus dari Auth Manager QGIS; "
            "nama dan URL koneksi tetap disimpan. Layer GeoHub di proyek tidak bisa dimuat sampai Anda masuk lagi.\n\n"
            "API key itu sendiri tetap berlaku di portal; cabut di pengaturan akun GeoHub bila tidak dipakai lagi.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            item.connection = sign_out(item.connection.name) or item.connection
            item.refresh()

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
