"""*Clone untuk edit…* and *Clone ulang*: build a clone GeoPackage in the background."""

from __future__ import annotations

import os

from qgis.core import QgsApplication
from qgis.gui import QgsFileWidget
from qgis.PyQt.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QMessageBox,
    QVBoxLayout,
)

from geohub_client import ApiError

from ..edit.sync import (
    SyncTask,
    reclone,
    remove_clone_from_project,
)
from ..offline.clone import (
    CloneCanceled,
    CloneInfo,
    CloneTask,
    add_clone_to_project,
    default_clone_folder,
    open_clone,
)
from ..settings import (
    Connection,
)
from .common import _sync_tasks, client_or_warn, html_escape, is_busy, save_pending_layer_edits, start_sync_task

IMPORTED_MESSAGE = "Diimpor dari sumber data — bisa diedit setelah dilepas dari sumber"
_running: set[CloneTask] = set()  # keeps task wrappers alive until they finish


class CloneDialog(QDialog):
    """Asks where to write the GeoPackage for *Clone untuk edit…*."""

    def __init__(self, asset: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Clone untuk edit")
        title = QLabel(f"Dataset: <b>{html_escape(asset.get('title') or asset['id'])}</b>")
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
    if info.dropped:
        bar.pushWarning(
            "GeoHub",
            f"{len(info.dropped)} properti tidak di-clone karena namanya bentrok dengan kolom lain: {', '.join(info.dropped)}",
        )
    if meta.imported:
        bar.pushWarning("GeoHub", IMPORTED_MESSAGE)
    elif not meta.can_write:
        bar.pushInfo("GeoHub", "Anda hanya punya akses baca ke dataset ini; clone dibuka hanya baca.")


def clone_error_text(error: Exception | None) -> str:
    if isinstance(error, ApiError):
        return f"{error.status}: {error.message}" if error.status else error.message
    return str(error) if error else "kesalahan tidak diketahui"


def start_reclone(iface, path: str, on_done=None) -> None:
    """*Clone ulang*: rebuild the GeoPackage from the server, carrying pending edits over."""
    if is_busy(iface, path):
        return
    parent = iface.mainWindow()
    bar = iface.messageBar()
    if not save_pending_layer_edits(parent, path):
        return
    client = client_or_warn(iface, path)
    if client is None:
        return
    answer = QMessageBox.question(
        parent,
        "Clone ulang",
        "GeoPackage clone ini akan dibangun ulang dari GeoHub. Edit yang belum dikirim dibawa ke clone baru "
        "berdasarkan geohub_id. Lanjutkan?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    )
    if answer != QMessageBox.StandardButton.Yes:
        return
    meta = open_clone(path)
    # The file is replaced, so QGIS must let go of it first.
    remove_clone_from_project(path)

    def done(info: CloneInfo | None, error: Exception | None) -> None:
        _sync_tasks.discard(task)
        if error is not None or info is None:
            add_clone_to_project(path)
            if isinstance(error, CloneCanceled):
                bar.pushInfo("GeoHub", "Clone ulang dibatalkan.")
            else:
                bar.pushCritical("GeoHub", f"Clone ulang gagal: {clone_error_text(error)}")
            return
        clone_finished_messages(iface, info)
        if on_done is not None:
            on_done(info)

    task = SyncTask(f"Clone ulang {meta.title}", lambda feedback: reclone(path, client, feedback), done)
    start_sync_task(task, path)
