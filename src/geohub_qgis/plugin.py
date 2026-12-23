"""Plugin shell: menu, layer context menu, browser providers and lifecycle."""

from __future__ import annotations

import configparser
from pathlib import Path

from qgis.core import Qgis, QgsApplication, QgsProject
from qgis.gui import QgsGui
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QAction, QMenu, QMessageBox

from . import freeze_watch, log
from .browser.provider import GeoHubDataItemProvider, GeoHubGuiProvider
from .edit.sync import project_clone_paths
from .i18n import tx
from .layer_auth import layer_target, rekey_project_layers
from .layer_source import TILE_PROVIDER
from .offline.clone import layer_clone_path, open_clone
from .processing.provider import GeoHubProcessingProvider
from .settings import Connection, get_connection, load_connections
from .ui.clone_dialog import start_clone, start_reclone
from .ui.conflict_dialog import show_conflicts
from .ui.connection_dialog import ConnectDialog
from .ui.item_actions import ItemActions
from .ui.publish_map_dialog import start_publish_map
from .ui.publish_vector_dialog import start_publish
from .ui.pull_action import start_pull
from .ui.push_edits_dialog import start_push
from .ui.search_dock import SearchDock

CONTEXT_MENU = "GeoHub"
NO_CLONE = tx("Pilih salah satu layer clone GeoHub di panel Layers terlebih dahulu.", 'Select a GeoHub clone layer in the Layers panel first.')
NO_ITEM = tx("Pilih layer GeoHub (layer OGC atau clone) di panel Layers terlebih dahulu.", 'Select a GeoHub layer (OGC layer or clone) in the Layers panel first.')


def plugin_version() -> str:
    parser = configparser.ConfigParser()
    parser.read(Path(__file__).with_name("metadata.txt"), encoding="utf-8")
    return parser.get("general", "version", fallback="?")


class GeoHubPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.menu: QMenu | None = None
        self.connect_action: QAction | None = None
        self.push_action: QAction | None = None
        self.pull_action: QAction | None = None
        self.conflicts_action: QAction | None = None
        self.reclone_action: QAction | None = None
        self.about_action: QAction | None = None
        self.search_action: QAction | None = None
        self.other_form_action: QAction | None = None
        self.publish_action: QAction | None = None
        self.publish_map_action: QAction | None = None
        self.context_menu: QMenu | None = None
        self.properties_action: QAction | None = None
        self.sharing_action: QAction | None = None
        self.portal_action: QAction | None = None
        self.clone_layer_action: QAction | None = None
        self.processing_provider: GeoHubProcessingProvider | None = None
        self.item_provider: GeoHubDataItemProvider | None = None
        self.browser_gui_provider: GeoHubGuiProvider | None = None
        self.actions: ItemActions | None = None
        self.search_dock: SearchDock | None = None

    def initGui(self):  # noqa: N802 - name required by QGIS
        log.install()
        freeze_watch.start_if_enabled()
        main = self.iface.mainWindow()
        self.actions = ItemActions(self.iface, start_clone, self._refresh_browser)
        self.menu = QMenu("GeoHub", main)
        self.connect_action = QAction(tx("Hubungkan…", 'Connect…'), main)
        self.connect_action.triggered.connect(lambda: self.show_connect_dialog())
        self.search_action = QAction(tx("Cari di GeoHub…", 'Search GeoHub…'), main)
        self.search_action.triggered.connect(self.show_search)
        self.properties_action = QAction(tx("Properti item GeoHub…", 'GeoHub item properties…'), main)
        self.properties_action.triggered.connect(lambda: self._on_item(self.actions.properties))
        self.sharing_action = QAction(tx("Berbagi…", 'Share…'), main)
        self.sharing_action.triggered.connect(lambda: self._on_item(self.actions.sharing))
        self.portal_action = QAction(tx("Buka di portal", 'Open in portal'), main)
        self.portal_action.triggered.connect(lambda: self._on_item(self.actions.open_in_portal))
        self.clone_layer_action = QAction(tx("Clone untuk edit…", 'Clone for editing…'), main)
        self.clone_layer_action.triggered.connect(self._clone_active_layer)
        self.publish_action = QAction(tx("Publikasikan layer ke GeoHub…", 'Publish layer to GeoHub…'), main)
        self.publish_action.triggered.connect(lambda: self.publish_layer(self.iface.activeLayer()))
        self.publish_map_action = QAction(tx("Simpan proyek sebagai peta GeoHub…", 'Save project as GeoHub map…'), main)
        self.publish_map_action.triggered.connect(lambda: self.publish_map())
        self.other_form_action = QAction(tx("Tambahkan sebagai vector tile", 'Add as vector tiles'), main)
        self.other_form_action.triggered.connect(self._add_other_form)
        self.push_action = QAction(tx("Kirim edit", 'Push edits'), main)
        self.push_action.triggered.connect(lambda: self._on_clone(start_push))
        self.pull_action = QAction(tx("Ambil terbaru", 'Pull latest'), main)
        self.pull_action.triggered.connect(lambda: self._on_clone(start_pull))
        self.conflicts_action = QAction(tx("Konflik…", 'Conflicts…'), main)
        self.conflicts_action.triggered.connect(lambda: self._on_clone(show_conflicts))
        self.reclone_action = QAction(tx("Clone ulang", 'Re-clone'), main)
        self.reclone_action.triggered.connect(lambda: self._on_clone(start_reclone))
        self.about_action = QAction(tx("Tentang", 'About'), main)
        self.about_action.triggered.connect(self._show_about)

        self.menu.addAction(self.connect_action)
        self.menu.addAction(self.search_action)
        self.menu.addAction(self.publish_action)
        self.menu.addAction(self.publish_map_action)
        self.menu.addSeparator()
        for action in self.item_actions():
            self.menu.addAction(action)
        self.menu.addSeparator()
        for action in self.sync_actions():
            self.menu.addAction(action)
        self.menu.addSeparator()
        self.menu.addAction(self.about_action)
        self.iface.pluginMenu().addMenu(self.menu)

        # Layer context menu: one *GeoHub* submenu, filled for the active layer by _fill_context_menu.
        # QGIS's own ``menu`` argument gave every action its own "GeoHub" submenu.
        self.context_menu = QMenu(CONTEXT_MENU, main)
        for layer_type in (Qgis.LayerType.Vector, Qgis.LayerType.VectorTile):
            self.iface.addCustomActionForLayerType(self.context_menu.menuAction(), "", layer_type, True)
        project = QgsProject.instance()
        project.layersAdded.connect(self._update_actions)
        project.layersRemoved.connect(self._update_actions)
        project.readProject.connect(self._rekey_loaded_project)
        self.iface.currentLayerChanged.connect(self._update_actions)
        # Sync tasks may change write access (e.g. *Aktifkan edit* after a pull).
        QgsApplication.taskManager().allTasksFinished.connect(self._update_actions)
        self._update_actions()

        self.processing_provider = GeoHubProcessingProvider()
        QgsApplication.processingRegistry().addProvider(self.processing_provider)
        self.item_provider = GeoHubDataItemProvider()
        QgsApplication.dataItemProviderRegistry().addProvider(self.item_provider)
        self.browser_gui_provider = GeoHubGuiProvider(self.iface, self.show_connect_dialog)
        self.browser_gui_provider.actions = self.actions
        self.browser_gui_provider.open_search = self.show_search
        self.browser_gui_provider.publish = lambda layer, connection: self.publish_layer(layer, connection)
        self.browser_gui_provider.publish_map = lambda connection: self.publish_map(connection)
        QgsGui.dataItemGuiProviderRegistry().addProvider(self.browser_gui_provider)

    def sync_actions(self) -> list[QAction]:
        return [a for a in (self.push_action, self.pull_action, self.conflicts_action, self.reclone_action) if a]

    def item_actions(self) -> list[QAction]:
        return [a for a in (self.properties_action, self.sharing_action, self.portal_action) if a]

    def _fill_context_menu(self) -> None:
        """Only what applies to the active layer: GeoHub layer or clone entries, and publish for any vector layer."""
        if self.context_menu is None:
            return
        self.context_menu.clear()
        layer = self.iface.activeLayer()
        if layer is None:
            return
        if layer_clone_path(layer):
            actions = self.item_actions() + self.sync_actions()
        elif layer_target(layer) is not None:
            actions = self.item_actions() + [a for a in (self.other_form_action, self.clone_layer_action) if a]
        else:
            actions = []
        for action in actions:
            self.context_menu.addAction(action)
        if layer.type() == Qgis.LayerType.Vector and self.publish_action is not None:
            if actions:
                self.context_menu.addSeparator()
            self.context_menu.addAction(self.publish_action)

    def unload(self):
        project = QgsProject.instance()
        for signal, slot in (
            (project.layersAdded, self._update_actions),
            (project.layersRemoved, self._update_actions),
            (project.readProject, self._rekey_loaded_project),
            (self.iface.currentLayerChanged, self._update_actions),
            (QgsApplication.taskManager().allTasksFinished, self._update_actions),
        ):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        if self.context_menu is not None:
            self.iface.removeCustomActionForLayerType(self.context_menu.menuAction())
            self.context_menu.deleteLater()
            self.context_menu = None
        if self.search_dock is not None:
            self.iface.removeDockWidget(self.search_dock)
            self.search_dock.deleteLater()
            self.search_dock = None
        if self.processing_provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.processing_provider)
            self.processing_provider = None
        if self.browser_gui_provider is not None:
            QgsGui.dataItemGuiProviderRegistry().removeProvider(self.browser_gui_provider)
            self.browser_gui_provider = None
        if self.item_provider is not None:
            QgsApplication.dataItemProviderRegistry().removeProvider(self.item_provider)
            self.item_provider = None
        if self.menu is not None:
            self.iface.pluginMenu().removeAction(self.menu.menuAction())
            self.menu.deleteLater()
            self.menu = None
        self.connect_action = self.push_action = self.pull_action = None
        self.conflicts_action = self.reclone_action = self.about_action = None
        self.search_action = self.properties_action = self.sharing_action = None
        self.other_form_action = self.publish_action = self.publish_map_action = None
        self.portal_action = self.clone_layer_action = None
        self.actions = None
        freeze_watch.stop()
        log.uninstall()

    # ------------------------------------------------------------ clone actions

    def current_item(self) -> tuple[Connection, str, str] | None:
        """``(connection, asset id, title)`` behind the active layer (a GeoHub OGC layer or a clone)."""
        layer = self.iface.activeLayer()
        if layer is None:
            return None
        found = layer_target(layer)
        if found is not None:
            connection, target = found
            return connection, target.asset_id, layer.name()
        path = layer_clone_path(layer)
        if not path:
            return None
        try:
            meta = open_clone(path)
        except ValueError:
            return None
        connection = get_connection(meta.connection)
        return (connection, meta.asset_id, layer.name()) if connection is not None else None

    def current_clone(self) -> str | None:
        """The active layer's clone, else the only clone in the project."""
        layer = self.iface.activeLayer()
        path = layer_clone_path(layer) if layer is not None else None
        if path:
            return path
        paths = project_clone_paths()
        return paths[0] if len(paths) == 1 else None

    def _update_actions(self, *_args) -> None:
        path = self.current_clone()
        try:
            can_write = bool(path) and open_clone(path).can_write
        except ValueError:
            path, can_write = None, False
        for action in self.sync_actions():
            action.setEnabled(bool(path))
        if self.push_action is not None:
            self.push_action.setEnabled(can_write)
        item = self.current_item()
        for action in self.item_actions():
            action.setEnabled(item is not None and bool(item[0].authcfg))
        target = layer_target(self.iface.activeLayer())
        if self.clone_layer_action is not None:
            self.clone_layer_action.setEnabled(target is not None)
        if self.other_form_action is not None:
            self.other_form_action.setEnabled(target is not None)
            tiles = target is not None and self.iface.activeLayer().providerType() == TILE_PROVIDER
            self.other_form_action.setText(tx("Tambahkan sebagai layer fitur", 'Add as feature layer') if tiles else tx("Tambahkan sebagai vector tile", 'Add as vector tiles'))
        self._fill_context_menu()

    def _on_clone(self, handler) -> None:
        path = self.current_clone()
        if not path:
            self.iface.messageBar().pushWarning("GeoHub", NO_CLONE)
            return
        try:
            open_clone(path)
        except ValueError as exc:
            self.iface.messageBar().pushCritical("GeoHub", str(exc))
            return
        handler(self.iface, path)
        self._update_actions()

    def _rekey_loaded_project(self, *_args) -> None:
        """A project saved before *Keluar*/*Masuk* names API keys that are gone; use the current ones."""
        changed = sum(rekey_project_layers(c) for c in load_connections() if c.authcfg)
        if changed:
            self.iface.messageBar().pushInfo("GeoHub", tx(f"{changed} layer GeoHub memakai API key koneksi yang sekarang.", f"{changed} GeoHub layers now use the connection's current API key."))

    def _on_item(self, handler) -> None:
        item = self.current_item()
        if item is None:
            self.iface.messageBar().pushWarning("GeoHub", NO_ITEM)
            return
        connection, asset_id, _title = item
        if not connection.authcfg:
            self.iface.messageBar().pushWarning(
                "GeoHub", tx(f"Koneksi '{connection.name}' sudah keluar. Masuk lagi lewat Browser > GeoHub.", f"Connection '{connection.name}' is signed out. Sign in again via Browser > GeoHub.")
            )
            return
        handler(connection, asset_id)

    def _add_other_form(self) -> None:
        """Add the active GeoHub layer's dataset again as vector tiles (from a feature layer) or features."""
        layer = self.iface.activeLayer()
        found = layer_target(layer)
        if found is None or self.actions is None:
            self.iface.messageBar().pushWarning("GeoHub", NO_ITEM)
            return
        connection, target = found
        self.actions.add_to_map(
            connection, {"id": target.asset_id, "title": layer.name()}, tiles=layer.providerType() != TILE_PROVIDER
        )

    def _clone_active_layer(self) -> None:
        found = layer_target(self.iface.activeLayer())
        if found is None:
            self.iface.messageBar().pushWarning("GeoHub", NO_ITEM)
            return
        connection, target = found
        if self.actions is not None:
            self.actions.clone(connection, {"id": target.asset_id, "title": self.iface.activeLayer().name()})

    # ------------------------------------------------------------ other

    def show_connect_dialog(self, existing: Connection | None = None):
        dialog = ConnectDialog(self.iface.mainWindow(), existing)
        if dialog.exec():
            self._refresh_browser()
            if self.search_dock is not None:
                self.search_dock.reload_connections()
            self._update_actions()

    def _refresh_browser(self) -> None:
        if self.item_provider is not None:
            self.item_provider.refresh()

    def publish_layer(self, layer=None, connection: Connection | None = None) -> None:
        """Open *Publikasikan layer ke GeoHub…* for ``layer`` (any vector layer, else the dialog's choice)."""
        if layer is not None and layer.type() != Qgis.LayerType.Vector:
            layer = None
        start_publish(self.iface, layer, connection, on_done=self._refresh_browser)

    def publish_map(self, connection: Connection | None = None) -> None:
        """Open *Simpan proyek sebagai peta GeoHub…* (the project's layers and view as a Map Studio map)."""
        start_publish_map(self.iface, connection, on_done=self._refresh_browser)

    def show_search(self) -> None:
        if self.actions is None:
            return
        if self.search_dock is None:
            self.search_dock = SearchDock(self.actions, self.iface.mainWindow())
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.search_dock)
        self.search_dock.reload_connections()
        self.search_dock.show()
        self.search_dock.raise_()
        self.search_dock.query_edit.setFocus()

    def _show_about(self):
        QMessageBox.information(
            self.iface.mainWindow(), tx("Tentang GeoHub", 'About GeoHub'), tx(f"GeoHub QGIS plugin versi {plugin_version()}", f"GeoHub QGIS plugin version {plugin_version()}")
        )
