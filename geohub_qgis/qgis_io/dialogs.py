"""Connect dialog (*GeoHub > Hubungkan…*) and the *Clone untuk edit…* flow."""

from __future__ import annotations

import os

from qgis.core import QgsApplication
from qgis.gui import QgsFileWidget
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from .client import ApiError, GeoHubClient
from .clone import CloneCanceled, CloneInfo, CloneTask, add_clone_to_project, default_clone_folder, open_clone
from .connection import (
    Connection,
    create_auth_config,
    get_connection,
    remove_auth_config,
    save_connection,
    valid_name,
)


class ConnectDialog(QDialog):
    """Asks for name, portal URL and API key; verifies them with GET /api/me before saving.

    The key goes straight to the QGIS Auth Manager; only the auth config id is
    stored in QgsSettings.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Hubungkan ke GeoHub")
        self.connection: Connection | None = None
        self.display_name = ""

        self.name_edit = QLineEdit()
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://geohub.contoh.id")
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("ghk_…")

        form = QFormLayout()
        form.addRow("Nama koneksi", self.name_edit)
        form.addRow("URL portal", self.url_edit)
        form.addRow("API key", self.key_edit)

        note = QLabel("API key disimpan terenkripsi di Auth Manager QGIS.")
        note.setWordWrap(True)
        note.setAlignment(Qt.AlignmentFlag.AlignLeft)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._connect)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(buttons)

    def _connect(self) -> None:
        name = self.name_edit.text().strip()
        base_url = self.url_edit.text().strip().rstrip("/")
        api_key = self.key_edit.text().strip()
        if not valid_name(name):
            QMessageBox.warning(self, "GeoHub", "Nama koneksi wajib diisi dan tidak boleh memuat '/' atau '\\'.")
            return
        if not base_url.lower().startswith(("http://", "https://")):
            QMessageBox.warning(self, "GeoHub", "URL portal harus diawali http:// atau https://.")
            return
        if not api_key:
            QMessageBox.warning(self, "GeoHub", "API key wajib diisi.")
            return

        try:
            authcfg = create_auth_config(name, api_key)
        except RuntimeError as exc:
            QMessageBox.critical(self, "GeoHub", str(exc))
            return

        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            me = GeoHubClient(base_url, authcfg).me() or {}
        except ApiError as exc:
            remove_auth_config(authcfg)
            error = _connect_error(exc)
        else:
            error = ""
        finally:
            QGuiApplication.restoreOverrideCursor()
        if error:
            QMessageBox.critical(self, "GeoHub", error)
            return

        previous = get_connection(name)
        connection = Connection(name, base_url, authcfg)
        save_connection(connection)
        if previous and previous.authcfg and previous.authcfg != authcfg:
            remove_auth_config(previous.authcfg)

        self.connection = connection
        user = me.get("user", me)  # /api/me returns the user object itself
        self.display_name = user.get("display_name") or user.get("username") or "?"
        QMessageBox.information(self, "GeoHub", f"Terhubung sebagai {self.display_name}")
        self.accept()


def _connect_error(exc: ApiError) -> str:
    if exc.status == 401:
        return f"API key ditolak oleh server: {exc.message}"
    if exc.status == 0:
        return f"Tidak dapat menghubungi portal: {exc.message}"
    return f"Gagal terhubung ({exc.status}): {exc.message}"


# ---------------------------------------------------------------- clone

IMPORTED_MESSAGE = "Diimpor dari sumber data — bisa diedit setelah dilepas dari sumber"
_running: set[CloneTask] = set()  # keeps task wrappers alive until they finish


class CloneDialog(QDialog):
    """Asks where to write the GeoPackage for *Clone untuk edit…*."""

    def __init__(self, asset: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Clone untuk edit")
        title = QLabel(f"Dataset: <b>{_html(asset.get('title') or asset['id'])}</b>")
        self.folder_widget = QgsFileWidget()
        self.folder_widget.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        self.folder_widget.setFilePath(default_clone_folder())
        note = QLabel(
            "Seluruh data yang boleh Anda baca diunduh ke GeoPackage baru di folder ini. "
            "Fitur GeometryCollection tidak ikut di-clone."
        )
        note.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Folder", self.folder_widget)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Clone")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(buttons)

    def folder(self) -> str:
        return self.folder_widget.filePath().strip()

    def _accept(self) -> None:
        folder = self.folder()
        if not folder:
            QMessageBox.warning(self, "GeoHub", "Pilih folder tujuan.")
            return
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, "GeoHub", f"Folder tidak dapat dibuat: {exc}")
            return
        self.accept()


def start_clone(iface, connection: Connection, asset: dict) -> None:
    """*Clone untuk edit…*: ask for a folder, clone in the background, add the layers."""
    dialog = CloneDialog(asset, iface.mainWindow())
    if not dialog.exec():
        return
    bar = iface.messageBar()

    def done(info: CloneInfo | None, error: Exception | None) -> None:
        _running.discard(task)
        if isinstance(error, CloneCanceled):
            bar.pushInfo("GeoHub", "Clone dibatalkan.")
            return
        if error is not None or info is None:
            bar.pushCritical("GeoHub", f"Clone gagal: {clone_error_text(error)}")
            return
        clone_finished_messages(iface, info)

    task = CloneTask(connection, asset, dialog.folder(), done)
    _running.add(task)
    QgsApplication.taskManager().addTask(task)


def clone_finished_messages(iface, info: CloneInfo) -> None:
    """Add the clone to the project and report the outcome in the message bar."""
    bar = iface.messageBar()
    meta = open_clone(info.path)
    layers = add_clone_to_project(info.path)
    bar.pushSuccess("GeoHub", f"Clone selesai: {len(layers)} layer di {info.path}")
    if info.skipped:
        bar.pushWarning("GeoHub", f"{info.skipped} fitur GeometryCollection tidak di-clone.")
    if meta.imported:
        bar.pushWarning("GeoHub", IMPORTED_MESSAGE)
    elif not meta.can_write:
        bar.pushInfo("GeoHub", "Anda hanya punya akses baca ke dataset ini; clone dibuka hanya baca.")


def clone_error_text(error: Exception | None) -> str:
    if isinstance(error, ApiError):
        return f"{error.status}: {error.message}" if error.status else error.message
    return str(error) if error else "kesalahan tidak diketahui"


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
