"""Plugin shell: menu and lifecycle. Feature actions are added in later tasks."""

from __future__ import annotations

import configparser
from pathlib import Path

from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import QMenu, QMessageBox


def plugin_version() -> str:
    parser = configparser.ConfigParser()
    parser.read(Path(__file__).with_name("metadata.txt"), encoding="utf-8")
    return parser.get("general", "version", fallback="?")


class GeoHubPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.menu: QMenu | None = None
        self.about_action: QAction | None = None

    def initGui(self):  # noqa: N802 - name required by QGIS
        self.menu = QMenu("GeoHub", self.iface.mainWindow())
        self.about_action = QAction("Tentang GeoHub", self.iface.mainWindow())
        self.about_action.triggered.connect(self._show_about)
        self.menu.addAction(self.about_action)
        self.iface.pluginMenu().addMenu(self.menu)

    def unload(self):
        if self.menu is not None:
            self.iface.pluginMenu().removeAction(self.menu.menuAction())
            self.menu.deleteLater()
            self.menu = None
        self.about_action = None

    def _show_about(self):
        QMessageBox.information(
            self.iface.mainWindow(), "Tentang GeoHub", f"GeoHub QGIS plugin versi {plugin_version()}"
        )
