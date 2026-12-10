"""Plugin shell: menu, layer context menu, browser providers and lifecycle."""

from __future__ import annotations

import configparser
from pathlib import Path

from qgis.core import Qgis, QgsApplication, QgsProject
from qgis.gui import QgsGui
from qgis.PyQt.QtWidgets import QAction, QMenu, QMessageBox

from .browser.provider import GeoHubDataItemProvider, GeoHubGuiProvider
from .edit.sync import project_clone_paths
from .offline.clone import layer_clone_path, open_clone
from .ui.clone_dialog import start_clone, start_reclone
from .ui.conflict_dialog import show_conflicts
from .ui.connection_dialog import ConnectDialog
from .ui.pull_action import start_pull
from .ui.push_edits_dialog import start_push

CONTEXT_MENU = "GeoHub"
NO_CLONE = "Pilih salah satu layer clone GeoHub di panel Layers terlebih dahulu."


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
        self.item_provider: GeoHubDataItemProvider | None = None
        self.browser_gui_provider: GeoHubGuiProvider | None = None

    def initGui(self):  # noqa: N802 - name required by QGIS
        main = self.iface.mainWindow()
        self.menu = QMenu("GeoHub", main)
        self.connect_action = QAction("Hubungkan…", main)
        self.connect_action.triggered.connect(self.show_connect_dialog)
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
        self.menu.addSeparator()
        for action in self.sync_actions():
            self.menu.addAction(action)
        self.menu.addSeparator()
        self.menu.addAction(self.about_action)
        self.iface.pluginMenu().addMenu(self.menu)

        # Layer context menu: only on clone layers (registered per layer).
        for action in self.sync_actions():
            self.iface.addCustomActionForLayerType(action, CONTEXT_MENU, Qgis.LayerType.Vector, False)
        project = QgsProject.instance()
        project.layersAdded.connect(self._register_layers)
        project.layersRemoved.connect(self._update_actions)
        self.iface.currentLayerChanged.connect(self._update_actions)
        # Sync tasks may change write access (e.g. *Aktifkan edit* after a pull).
        QgsApplication.taskManager().allTasksFinished.connect(self._update_actions)
        self._register_layers(list(project.mapLayers().values()))

        self.item_provider = GeoHubDataItemProvider()
        QgsApplication.dataItemProviderRegistry().addProvider(self.item_provider)
        self.browser_gui_provider = GeoHubGuiProvider(self.iface, self.show_connect_dialog)
        self.browser_gui_provider.clone_handler = lambda connection, asset: start_clone(self.iface, connection, asset)
        QgsGui.dataItemGuiProviderRegistry().addProvider(self.browser_gui_provider)

    def sync_actions(self) -> list[QAction]:
        return [a for a in (self.push_action, self.pull_action, self.conflicts_action, self.reclone_action) if a]

    def unload(self):
        project = QgsProject.instance()
        for signal, slot in (
            (project.layersAdded, self._register_layers),
            (project.layersRemoved, self._update_actions),
            (self.iface.currentLayerChanged, self._update_actions),
            (QgsApplication.taskManager().allTasksFinished, self._update_actions),
        ):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        for action in self.sync_actions():
            self.iface.removeCustomActionForLayerType(action)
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

    # ------------------------------------------------------------ clone actions

    def _register_layers(self, layers) -> None:
        for layer in layers:
            if layer_clone_path(layer):
                for action in self.sync_actions():
                    self.iface.addCustomActionForLayer(action, layer)
        self._update_actions()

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

    # ------------------------------------------------------------ other

    def show_connect_dialog(self):
        dialog = ConnectDialog(self.iface.mainWindow())
        if dialog.exec() and self.item_provider is not None:
            self.item_provider.refresh()

    def _show_about(self):
        QMessageBox.information(
            self.iface.mainWindow(), "Tentang GeoHub", f"GeoHub QGIS plugin versi {plugin_version()}"
        )
