"""Plugin shell: menu, browser providers and lifecycle."""

from __future__ import annotations

import configparser
from pathlib import Path

from qgis.core import QgsApplication
from qgis.gui import QgsGui
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import QMenu, QMessageBox

from .qgis_io.browser import GeoHubDataItemProvider, GeoHubGuiProvider
from .qgis_io.dialogs import ConnectDialog, start_clone


def plugin_version() -> str:
    parser = configparser.ConfigParser()
    parser.read(Path(__file__).with_name("metadata.txt"), encoding="utf-8")
    return parser.get("general", "version", fallback="?")


class GeoHubPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.menu: QMenu | None = None
        self.connect_action: QAction | None = None
        self.about_action: QAction | None = None
        self.item_provider: GeoHubDataItemProvider | None = None
        self.browser_gui_provider: GeoHubGuiProvider | None = None

    def initGui(self):  # noqa: N802 - name required by QGIS
        main = self.iface.mainWindow()
        self.menu = QMenu("GeoHub", main)
        self.connect_action = QAction("Hubungkan…", main)
        self.connect_action.triggered.connect(self.show_connect_dialog)
        self.menu.addAction(self.connect_action)
        self.menu.addSeparator()
        self.about_action = QAction("Tentang GeoHub", main)
        self.about_action.triggered.connect(self._show_about)
        self.menu.addAction(self.about_action)
        self.iface.pluginMenu().addMenu(self.menu)

        self.item_provider = GeoHubDataItemProvider()
        QgsApplication.dataItemProviderRegistry().addProvider(self.item_provider)
        self.browser_gui_provider = GeoHubGuiProvider(self.iface, self.show_connect_dialog)
        self.browser_gui_provider.clone_handler = lambda connection, asset: start_clone(self.iface, connection, asset)
        QgsGui.dataItemGuiProviderRegistry().addProvider(self.browser_gui_provider)

    def unload(self):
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
        self.connect_action = None
        self.about_action = None

    def show_connect_dialog(self):
        dialog = ConnectDialog(self.iface.mainWindow())
        if dialog.exec() and self.item_provider is not None:
            self.item_provider.refresh()

    def _show_about(self):
        QMessageBox.information(
            self.iface.mainWindow(), "Tentang GeoHub", f"GeoHub QGIS plugin versi {plugin_version()}"
        )
