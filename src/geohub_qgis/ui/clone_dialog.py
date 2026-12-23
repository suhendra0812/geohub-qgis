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
from ..i18n import tx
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

IMPORTED_MESSAGE = tx("Diimpor dari sumber data — bisa diedit setelah dilepas dari sumber", 'Imported from a data source — editable after it is detached from the source')
_running: set[CloneTask] = set()  # keeps task wrappers alive until they finish


class CloneDialog(QDialog):
    """Asks where to write the GeoPackage for *Clone untuk edit…*."""

    def __init__(self, asset: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tx("Clone untuk edit", 'Clone for editing'))
        title = QLabel(tx(f"Dataset: <b>{html_escape(asset.get('title') or asset['id'])}</b>", f"Dataset: <b>{html_escape(asset.get('title') or asset['id'])}</b>"))
        self.folder_widget = QgsFileWidget()
        self.folder_widget.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        self.folder_widget.setFilePath(default_clone_folder())
        note = QLabel(
            tx(
"Seluruh data yang boleh Anda baca diunduh ke GeoPackage baru di folder ini. "
            "Fitur GeometryCollection tidak ikut di-clone."
, 'All data you may read is downloaded into a new GeoPackage in this folder. GeometryCollection features are not cloned.')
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
            QMessageBox.warning(self, "GeoHub", tx("Pilih folder tujuan.", 'Choose a destination folder.'))
            return
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, "GeoHub", tx(f"Folder tidak dapat dibuat: {exc}", f"The folder could not be created: {exc}"))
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
            bar.pushInfo("GeoHub", tx("Clone dibatalkan.", 'Clone canceled.'))
            return
        if error is not None or info is None:
            bar.pushCritical("GeoHub", tx(f"Clone gagal: {clone_error_text(error)}", f"Clone failed: {clone_error_text(error)}"))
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
    bar.pushSuccess("GeoHub", tx(f"Clone selesai: {len(layers)} layer di {info.path}", f"Clone finished: {len(layers)} layers in {info.path}"))
    if info.skipped:
        bar.pushWarning("GeoHub", tx(f"{info.skipped} fitur GeometryCollection tidak di-clone.", f"{info.skipped} GeometryCollection features were not cloned."))
    if info.dropped:
        bar.pushWarning(
            "GeoHub",
            tx(f"{len(info.dropped)} properti tidak di-clone karena namanya bentrok dengan kolom lain: {', '.join(info.dropped)}", f"{len(info.dropped)} properties were not cloned because their names clash with other columns: {', '.join(info.dropped)}"),
        )
    if meta.imported:
        bar.pushWarning("GeoHub", IMPORTED_MESSAGE)
    elif not meta.can_write:
        bar.pushInfo("GeoHub", tx("Anda hanya punya akses baca ke dataset ini; clone dibuka hanya baca.", 'You only have read access to this dataset; the clone is read-only.'))


def clone_error_text(error: Exception | None) -> str:
    if isinstance(error, ApiError):
        return f"{error.status}: {error.message}" if error.status else error.message
    return str(error) if error else tx("kesalahan tidak diketahui", 'unknown error')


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
        tx("Clone ulang", 'Re-clone'),
        tx(
"GeoPackage clone ini akan dibangun ulang dari GeoHub. Edit yang belum dikirim dibawa ke clone baru "
        "berdasarkan geohub_id. Lanjutkan?"
, 'This clone GeoPackage will be rebuilt from GeoHub. Unsent edits are carried over to the new clone by geohub_id. Continue?'),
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
                bar.pushInfo("GeoHub", tx("Clone ulang dibatalkan.", 'Re-clone canceled.'))
            else:
                bar.pushCritical("GeoHub", tx(f"Clone ulang gagal: {clone_error_text(error)}", f"Re-clone failed: {clone_error_text(error)}"))
            return
        clone_finished_messages(iface, info)
        if on_done is not None:
            on_done(info)

    task = SyncTask(tx(f"Clone ulang {meta.title}", f"Re-clone {meta.title}"), lambda feedback: reclone(path, client, feedback), done)
    start_sync_task(task, path)
