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
from .layer_auth import layer_target, rekey_project_layers
from .offline.clone import layer_clone_path, open_clone
from .settings import Connection, get_connection, load_connections
from .ui.clone_dialog import start_clone, start_reclone
from .ui.conflict_dialog import show_conflicts
from .ui.connection_dialog import ConnectDialog
from .ui.item_actions import ItemActions
from .ui.pull_action import start_pull
from .ui.push_edits_dialog import start_push
from .ui.search_dock import SearchDock

CONTEXT_MENU = "GeoHub"
NO_CLONE = "Pilih salah satu layer clone GeoHub di panel Layers terlebih dahulu."
NO_ITEM = "Pilih layer GeoHub (layer OGC atau clone) di panel Layers terlebih dahulu."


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
        self.properties_action: QAction | None = None
        self.sharing_action: QAction | None = None
        self.portal_action: QAction | None = None
        self.clone_layer_action: QAction | None = None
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
        self.connect_action = QAction("Hubungkan…", main)
        self.connect_action.triggered.connect(lambda: self.show_connect_dialog())
        self.search_action = QAction("Cari di GeoHub…", main)
        self.search_action.triggered.connect(self.show_search)
        self.properties_action = QAction("Properti item GeoHub…", main)
        self.properties_action.triggered.connect(lambda: self._on_item(self.actions.properties))
        self.sharing_action = QAction("Berbagi…", main)
        self.sharing_action.triggered.connect(lambda: self._on_item(self.actions.sharing))
        self.portal_action = QAction("Buka di portal", main)
        self.portal_action.triggered.connect(lambda: self._on_item(self.actions.open_in_portal))
        self.clone_layer_action = QAction("Clone untuk edit…", main)
        self.clone_layer_action.triggered.connect(self._clone_active_layer)
        self.push_action = QAction("Kirim edit", main)
        self.push_action.triggered.connect(lambda: self._on_clone(start_push))
        self.pull_action = QAction("Ambil terbaru", main)
        self.pull_action.triggered.connect(lambda: self._on_clone(start_pull))
        self.conflicts_action = QAction("Konflik…", main)
        self.conflicts_action.triggered.connect(lambda: self._on_clone(show_conflicts))
        self.reclone_action = QAction("Clone ulang", main)
        self.reclone_action.triggered.connect(lambda: self._on_clone(start_reclone))
        self.about_action = QAction("Tentang", main)
        self.about_action.triggered.connect(self._show_about)

        self.menu.addAction(self.connect_action)
        self.menu.addAction(self.search_action)
        self.menu.addSeparator()
        for action in self.item_actions():
            self.menu.addAction(action)
        self.menu.addSeparator()
        for action in self.sync_actions():
            self.menu.addAction(action)
        self.menu.addSeparator()
        self.menu.addAction(self.about_action)
        self.iface.pluginMenu().addMenu(self.menu)

        # Layer context menu: only on GeoHub layers (registered per layer).
        for action in self.layer_menu_actions():
            self.iface.addCustomActionForLayerType(action, CONTEXT_MENU, Qgis.LayerType.Vector, False)
        project = QgsProject.instance()
        project.layersAdded.connect(self._register_layers)
        project.layersRemoved.connect(self._update_actions)
        project.readProject.connect(self._rekey_loaded_project)
        self.iface.currentLayerChanged.connect(self._update_actions)
        # Sync tasks may change write access (e.g. *Aktifkan edit* after a pull).
        QgsApplication.taskManager().allTasksFinished.connect(self._update_actions)
        self._register_layers(list(project.mapLayers().values()))

        self.item_provider = GeoHubDataItemProvider()
        QgsApplication.dataItemProviderRegistry().addProvider(self.item_provider)
        self.browser_gui_provider = GeoHubGuiProvider(self.iface, self.show_connect_dialog)
        self.browser_gui_provider.actions = self.actions
        self.browser_gui_provider.open_search = self.show_search
        QgsGui.dataItemGuiProviderRegistry().addProvider(self.browser_gui_provider)

    def sync_actions(self) -> list[QAction]:
        return [a for a in (self.push_action, self.pull_action, self.conflicts_action, self.reclone_action) if a]

    def item_actions(self) -> list[QAction]:
        return [a for a in (self.properties_action, self.sharing_action, self.portal_action) if a]

    def layer_menu_actions(self) -> list[QAction]:
        clone = [self.clone_layer_action] if self.clone_layer_action else []
        return self.item_actions() + clone + self.sync_actions()

    def unload(self):
        project = QgsProject.instance()
        for signal, slot in (
            (project.layersAdded, self._register_layers),
            (project.layersRemoved, self._update_actions),
            (project.readProject, self._rekey_loaded_project),
            (self.iface.currentLayerChanged, self._update_actions),
            (QgsApplication.taskManager().allTasksFinished, self._update_actions),
        ):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        for action in self.layer_menu_actions():
            self.iface.removeCustomActionForLayerType(action)
        if self.search_dock is not None:
            self.iface.removeDockWidget(self.search_dock)
            self.search_dock.deleteLater()
            self.search_dock = None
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
        self.portal_action = self.clone_layer_action = None
        self.actions = None
        freeze_watch.stop()
        log.uninstall()

    # ------------------------------------------------------------ clone actions

    def _register_layers(self, layers) -> None:
        for layer in layers:
            if layer_clone_path(layer):
                actions = self.item_actions() + self.sync_actions()
            elif layer_target(layer) is not None:
                actions = self.item_actions() + ([self.clone_layer_action] if self.clone_layer_action else [])
            else:
                continue
            for action in actions:
                self.iface.addCustomActionForLayer(action, layer)
        self._update_actions()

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
        if self.clone_layer_action is not None:
            self.clone_layer_action.setEnabled(layer_target(self.iface.activeLayer()) is not None)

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
            self.iface.messageBar().pushInfo("GeoHub", f"{changed} layer GeoHub memakai API key koneksi yang sekarang.")

    def _on_item(self, handler) -> None:
        item = self.current_item()
        if item is None:
            self.iface.messageBar().pushWarning("GeoHub", NO_ITEM)
            return
        connection, asset_id, _title = item
        if not connection.authcfg:
            self.iface.messageBar().pushWarning(
                "GeoHub", f"Koneksi '{connection.name}' sudah keluar. Masuk lagi lewat Browser > GeoHub."
            )
            return
        handler(connection, asset_id)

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
            self.iface.mainWindow(), "Tentang GeoHub", f"GeoHub QGIS plugin versi {plugin_version()}"
        )
