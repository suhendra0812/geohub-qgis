"""*Publikasikan layer ke GeoHub…*: upload a QGIS vector layer as a new dataset in the background."""

from __future__ import annotations

from qgis.core import Qgis, QgsApplication, QgsFeedback
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt import sip
from qgis.PyQt.QtWidgets import (
    QCheckBox,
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
from ..network import make_client
from ..publish.vector import PublishCanceled, PublishResult, prepare_source, publish_vector
from ..settings import Connection, get_connection, load_connections
from .common import error_text, html_escape, open_in_portal, run_in_background

_running: set[SyncTask] = set()  # keeps task wrappers alive until they finish
ROOT_FOLDER = tx("(folder akar)", '(root folder)')


class PublishVectorDialog(QDialog):
    """Asks for the layer, the portal and the dataset's title, access and folder."""

    def __init__(self, parent=None, layer=None, connection: Connection | None = None):
        super().__init__(parent)
        self.setWindowTitle(tx("Publikasikan layer ke GeoHub", 'Publish layer to GeoHub'))
        self.setMinimumWidth(460)

        self.connection_combo = QComboBox()
        for conn in load_connections():
            if conn.authcfg:
                self.connection_combo.addItem(conn.name, conn.name)
        if connection is not None:
            self.connection_combo.setCurrentIndex(max(self.connection_combo.findData(connection.name), 0))
        self.layer_combo = QgsMapLayerComboBox()
        self.layer_combo.setFilters(Qgis.LayerFilters(Qgis.LayerFilter.VectorLayer))
        if layer is not None:
            self.layer_combo.setLayer(layer)
        self.selected_box = QCheckBox(tx("Hanya fitur yang terpilih", 'Selected features only'))
        self.title_edit = QLineEdit()
        self.description_edit = QPlainTextEdit()
        self.description_edit.setFixedHeight(70)
        self.access_combo = QComboBox()
        for value, label in ACCESS_LABELS.items():
            self.access_combo.addItem(label, value)
        self.folder_combo = QComboBox()
        self.folder_combo.addItem(ROOT_FOLDER, "")
        self.info = QLabel("")
        self.info.setWordWrap(True)

        form = QFormLayout()
        form.addRow("Portal", self.connection_combo)
        form.addRow("Layer", self.layer_combo)
        form.addRow("", self.selected_box)
        form.addRow(tx("Judul", 'Title'), self.title_edit)
        form.addRow(tx("Deskripsi", 'Description'), self.description_edit)
        form.addRow(tx("Akses", 'Access'), self.access_combo)
        form.addRow("Folder", self.folder_combo)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText(tx("Publikasikan", 'Publish'))
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.info)
        layout.addWidget(buttons)

        self.layer_combo.layerChanged.connect(self._layer_changed)
        self.connection_combo.currentIndexChanged.connect(self._load_folders)
        self._layer_changed()
        self._load_folders()
        if self.connection_combo.count() == 0:
            self.info.setText(tx("Belum ada koneksi yang masuk. Pakai GeoHub > Hubungkan… dulu.", 'No signed-in connection. Use GeoHub > Connect… first.'))
            self.ok_button.setEnabled(False)

    # ------------------------------------------------------------ state

    def connection(self) -> Connection | None:
        name = self.connection_combo.currentData()
        return get_connection(name) if name else None

    def layer(self):
        return self.layer_combo.currentLayer()

    def folder_id(self) -> str:
        return self.folder_combo.currentData() or ""

    def _layer_changed(self, *_args) -> None:
        layer = self.layer()
        if layer is None:
            self.ok_button.setEnabled(False)
            return
        self.title_edit.setText(layer.name())
        self.selected_box.setEnabled(bool(layer.selectedFeatureCount()))
        self.selected_box.setChecked(False)
        try:
            source = prepare_source(layer)
        except ValueError as exc:
            self.info.setText(f"<span style='color:#b35900'>{html_escape(str(exc))}</span>")
            self.ok_button.setEnabled(False)
            return
        text = tx(f"{source.geometry_type}, {source.feature_count:,} fitur, {len(source.columns)} kolom", f"{source.geometry_type}, {source.feature_count:,} features, {len(source.columns)} columns").replace(",", ".")
        if source.skipped_fields:
            text += tx(f". Kolom tidak ikut (jenis tidak didukung): {', '.join(source.skipped_fields)}", f". Columns left out (unsupported type): {', '.join(source.skipped_fields)}")
        self.info.setText(html_escape(text))
        self.ok_button.setEnabled(self.connection_combo.count() > 0)

    def _load_folders(self, *_args) -> None:
        connection = self.connection()
        while self.folder_combo.count() > 1:
            self.folder_combo.removeItem(1)
        if connection is None:
            return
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
        if self.access_combo.currentData() == "public":
            answer = QMessageBox.question(
                self, "GeoHub", tx("Jadikan dataset ini publik? Siapa pun, termasuk yang tidak masuk, dapat melihatnya.", 'Make this dataset public? Anyone, including people not signed in, can see it.')
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.accept()

    def details(self) -> dict:
        return {
            "title": self.title_edit.text().strip(),
            "description": self.description_edit.toPlainText().strip(),
            "access": self.access_combo.currentData(),
            "folder": self.folder_id(),
        }


def start_publish(iface, layer=None, connection: Connection | None = None, on_done=None) -> None:
    """Ask for the details, then upload ``layer`` in the background; ``on_done()`` runs after a publish."""
    dialog = PublishVectorDialog(iface.mainWindow(), layer, connection)
    if not dialog.exec():
        return
    conn, chosen = dialog.connection(), dialog.layer()
    if conn is None or chosen is None:
        return
    bar = iface.messageBar()
    try:
        source = prepare_source(chosen, dialog.selected_box.isChecked())
    except ValueError as exc:
        bar.pushCritical("GeoHub", str(exc))
        return
    details = dialog.details()
    client = make_client(conn.base_url, conn.authcfg)

    def work(feedback: QgsFeedback) -> PublishResult:
        return publish_vector(client, source, details, feedback)

    def done(result: PublishResult | None, error: Exception | None) -> None:
        _running.discard(task)
        if isinstance(error, PublishCanceled):
            _report(iface, conn, error.result, canceled=True)
        elif error is not None or result is None:
            bar.pushCritical("GeoHub", tx(f"Publikasi gagal: {error_text(error)}", f"Publishing failed: {error_text(error)}"))
        else:
            _report(iface, conn, result)
        if on_done is not None:
            on_done()

    task = SyncTask(tx(f"GeoHub: publikasi {details['title']}", f"GeoHub: publish {details['title']}"), work, done)
    _running.add(task)
    QgsApplication.taskManager().addTask(task)
    bar.pushInfo("GeoHub", tx(f"Mengunggah {source.feature_count} fitur ke {conn.name}…", f"Uploading {source.feature_count} features to {conn.name}…"))


def _report(iface, conn: Connection, result: PublishResult, canceled: bool = False) -> None:
    title = result.asset.get("title", "")
    parts = [tx(f"{result.sent} fitur terkirim", f"{result.sent} features sent")]
    if result.skipped_geometry:
        parts.append(tx(f"{result.skipped_geometry} dilewati (geometri tidak didukung)", f"{result.skipped_geometry} skipped (unsupported geometry)"))
    if result.rejected:
        parts.append(tx(f"{len(result.rejected)} ditolak server (mis. {html_escape(result.rejected[0][1])})", f"{len(result.rejected)} rejected by the server (e.g. {html_escape(result.rejected[0][1])})"))
    prefix = tx("Publikasi dibatalkan", 'Publishing canceled') if canceled else tx("Dataset dibuat", 'Dataset created')
    text = f'{prefix}: "{html_escape(title)}", ' + ", ".join(parts) + "."
    if canceled:
        text += tx(" Yang sudah terkirim tetap ada di GeoHub.", ' What was already sent stays in GeoHub.')
    clean = not (canceled or result.rejected or result.skipped_geometry)
    bar = iface.messageBar()
    item = bar.createMessage("GeoHub", text)
    asset_id = result.asset.get("id")
    if asset_id:
        button = QPushButton(tx("Buka di portal", 'Open in portal'))
        button.clicked.connect(lambda: open_in_portal(conn.base_url, asset_id))
        item.layout().addWidget(button)
    bar.pushWidget(item, Qgis.MessageLevel.Success if clean else Qgis.MessageLevel.Warning)
