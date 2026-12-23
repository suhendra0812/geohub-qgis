"""*Simpan proyek sebagai peta GeoHub…*: save the QGIS project as a Map Studio map."""

from __future__ import annotations

from qgis.core import Qgis, QgsProject
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ..edit.sync import SyncTask
from ..i18n import tx
from ..item_info import ACCESS_LABELS
from ..maps.export import MapDraft, collect_project, publish_map
from ..network import make_client
from ..settings import Connection, get_connection, load_connections
from .common import error_text, html_escape, open_in_portal, run_in_background

_running: set[SyncTask] = set()
ROOT_FOLDER = tx("(folder akar)", '(root folder)')


class PublishMapDialog(QDialog):
    """Asks for the portal, title, access and folder, and shows what the project will become."""

    def __init__(self, canvas, parent=None, connection: Connection | None = None):
        super().__init__(parent)
        self.canvas = canvas
        self.draft: MapDraft | None = None
        self.setWindowTitle(tx("Simpan proyek sebagai peta GeoHub", 'Save project as GeoHub map'))
        self.setMinimumWidth(480)
        self.connection_combo = QComboBox()
        for conn in load_connections():
            if conn.authcfg:
                self.connection_combo.addItem(conn.name, conn.name)
        if connection is not None:
            self.connection_combo.setCurrentIndex(max(self.connection_combo.findData(connection.name), 0))
        self.title_edit = QLineEdit(QgsProject.instance().title() or QgsProject.instance().baseName())
        self.description_edit = QPlainTextEdit()
        self.description_edit.setFixedHeight(60)
        self.access_combo = QComboBox()
        for value, label in ACCESS_LABELS.items():
            self.access_combo.addItem(label, value)
        self.folder_combo = QComboBox()
        self.folder_combo.addItem(ROOT_FOLDER, "")
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.RichText)

        form = QFormLayout()
        form.addRow("Portal", self.connection_combo)
        form.addRow(tx("Judul", 'Title'), self.title_edit)
        form.addRow(tx("Deskripsi", 'Description'), self.description_edit)
        form.addRow(tx("Akses", 'Access'), self.access_combo)
        form.addRow("Folder", self.folder_combo)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText(tx("Simpan peta", 'Save map'))
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.info)
        layout.addWidget(buttons)

        self.connection_combo.currentIndexChanged.connect(self._connection_changed)
        if self.connection_combo.count() == 0:
            self.info.setText(tx("Belum ada koneksi yang masuk. Pakai GeoHub > Hubungkan… dulu.", 'No signed-in connection. Use GeoHub > Connect… first.'))
            self.ok_button.setEnabled(False)
        else:
            self._connection_changed()

    def connection(self) -> Connection | None:
        name = self.connection_combo.currentData()
        return get_connection(name) if name else None

    def _connection_changed(self, *_args) -> None:
        connection = self.connection()
        while self.folder_combo.count() > 1:
            self.folder_combo.removeItem(1)
        if connection is None:
            return
        self.draft = collect_project(connection, self.canvas)
        text = tx(f"{len(self.draft.layers)} layer akan disimpan: {self.draft.hosted} dirujuk dari GeoHub, {self.draft.embedded} ditanam.", f"{len(self.draft.layers)} layers will be saved: {self.draft.hosted} referenced from GeoHub, {self.draft.embedded} embedded.")
        if self.draft.notes:
            text += tx("<br>Tidak ikut / perhatian:<ul>", '<br>Left out / note:<ul>') + "".join(f"<li>{html_escape(n)}</li>" for n in self.draft.notes) + "</ul>"
        self.info.setText(text)
        self.ok_button.setEnabled(bool(self.draft.layers))
        client = make_client(connection.base_url, connection.authcfg)
        run_in_background(f"GeoHub: folder {connection.name}", client.folders, self._folders_loaded)

    def _folders_loaded(self, folders, error) -> None:
        if sip.isdeleted(self) or error is not None or not folders:
            return
        for folder in folders:
            self.folder_combo.addItem(folder.get("title") or folder["id"], folder["id"])

    def _accept(self) -> None:
        if not self.title_edit.text().strip():
            QMessageBox.warning(self, "GeoHub", tx("Judul wajib diisi.", 'A title is required.'))
            return
        self.accept()

    def details(self) -> dict:
        return {
            "title": self.title_edit.text().strip(),
            "description": self.description_edit.toPlainText().strip(),
            "access": self.access_combo.currentData(),
            "folder": self.folder_combo.currentData() or "",
        }


def start_publish_map(iface, connection: Connection | None = None, on_done=None) -> None:
    dialog = PublishMapDialog(iface.mapCanvas(), iface.mainWindow(), connection)
    if not dialog.exec() or dialog.draft is None:
        return
    conn = dialog.connection()
    if conn is None:
        return
    draft, details = dialog.draft, dialog.details()
    bar = iface.messageBar()
    client = make_client(conn.base_url, conn.authcfg)

    def done(result, error) -> None:
        if error is not None or result is None:
            bar.pushCritical("GeoHub", tx(f"Peta gagal disimpan: {error_text(error)}", f"Failed to save the map: {error_text(error)}"))
        else:
            _report(iface, conn, result)
        if on_done is not None:
            on_done()

    task = run_in_background(tx(f"GeoHub: simpan peta {details['title']}", f"GeoHub: save map {details['title']}"), lambda: publish_map(client, draft, details), done)
    _running.add(task)
    bar.pushInfo("GeoHub", tx(f"Menyimpan peta ke {conn.name}…", f"Saving the map to {conn.name}…"))


def _report(iface, conn: Connection, result: dict) -> None:
    asset = result["asset"]
    text = tx(f'Peta "{html_escape(asset.get("title", ""))}" disimpan dengan {result["layers"]} layer.', f'Map "{html_escape(asset.get("title", ""))}" saved with {result["layers"]} layers.')
    if result["notes"]:
        text += " Perhatian: " + html_escape("; ".join(result["notes"]))
    bar = iface.messageBar()
    item = bar.createMessage("GeoHub", text)
    button = QPushButton(tx("Buka di portal", 'Open in portal'))
    button.clicked.connect(lambda: open_in_portal(conn.base_url, asset["id"]))
    item.layout().addWidget(button)
    bar.pushWidget(item, Qgis.MessageLevel.Warning if result["notes"] else Qgis.MessageLevel.Success)


