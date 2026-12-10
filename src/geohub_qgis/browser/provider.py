"""QGIS Browser providers: the data item provider and the context-menu GUI provider."""

from __future__ import annotations

from collections.abc import Callable

from qgis.core import Qgis, QgsDataItemProvider
from qgis.gui import QgsDataItemGuiProvider
from qgis.PyQt import sip
from qgis.PyQt.QtWidgets import QAction, QMessageBox

from ..settings import Connection, remove_connection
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
