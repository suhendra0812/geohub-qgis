"""Helpers shared by the dialogs: background tasks, the sync-task registry and pre-flight checks."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QMessageBox,
)

from geohub_client import ApiError, GeoHubClient

from ..edit.sync import (
    SyncError,
    SyncTask,
    client_for_clone,
    project_clone_layers,
)
from ..i18n import tx
from ..layer_source import portal_item_url


def html_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def open_in_portal(base_url: str, asset_id: str) -> None:
    QDesktopServices.openUrl(QUrl(portal_item_url(base_url, asset_id)))


# ---------------------------------------------------------------- background calls

_background: set[SyncTask] = set()  # keeps task wrappers alive until they finish


def run_in_background(
    description: str, work: Callable[[], Any], on_done: Callable[[Any, Exception | None], None]
) -> SyncTask:
    """Run ``work()`` (a blocking client call) in a QgsTask; ``on_done(result, error)`` runs on the main thread."""

    def done(result: Any, error: Exception | None) -> None:
        _background.discard(task)
        on_done(result, error)

    task = SyncTask(description, lambda _feedback: work(), done)
    _background.add(task)
    QgsApplication.taskManager().addTask(task)
    return task


# ---------------------------------------------------------------- sync

_sync_tasks: set[SyncTask] = set()  # keeps task wrappers alive until they finish


def start_sync_task(task: SyncTask, path: str) -> None:
    task.clone_path = os.path.normcase(os.path.abspath(path))
    _sync_tasks.add(task)
    QgsApplication.taskManager().addTask(task)


def is_busy(iface, path: str) -> bool:
    """True (and a warning) while another sync task works on the same clone."""
    key = os.path.normcase(os.path.abspath(path))
    if any(getattr(t, "clone_path", None) == key for t in _sync_tasks):
        iface.messageBar().pushWarning("GeoHub", tx("Proses sinkron lain untuk clone ini masih berjalan; tunggu sampai selesai.", 'Another sync for this clone is still running; wait for it to finish.'))
        return True
    return False


def save_pending_layer_edits(parent, path: str) -> bool:
    """Unsaved edits in the clone's layers must reach the GeoPackage first; ask, then commit."""
    layers = [layer for layer in project_clone_layers(path) if layer.isEditable() and layer.isModified()]
    if not layers:
        return True
    answer = QMessageBox.question(
        parent,
        "GeoHub",
        tx("Ada edit yang belum disimpan di layer clone ini. Simpan edit sekarang?", 'This clone layer has unsaved edits. Save them now?'),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    )
    if answer != QMessageBox.StandardButton.Yes:
        return False
    for layer in layers:
        if not layer.commitChanges(False):
            QMessageBox.critical(
                parent, "GeoHub", tx(f"Edit layer {layer.name()} gagal disimpan:\n", f"Could not save the edits of layer {layer.name()}:\n") + "\n".join(layer.commitErrors())
            )
            return False
    return True


def client_or_warn(iface, path: str) -> GeoHubClient | None:
    try:
        return client_for_clone(path)
    except (SyncError, ValueError) as exc:
        iface.messageBar().pushCritical("GeoHub", str(exc))
        return None


def error_text(exc: Exception | None) -> str:
    """A user-facing sentence for a failed client call."""
    if isinstance(exc, ApiError):
        if exc.status == 0:
            return tx(f"Tidak dapat menghubungi portal: {exc.message}", f"Cannot reach the portal: {exc.message}")
        if exc.status == 403:
            return tx(f"Tidak diizinkan: {exc.message}", f"Not allowed: {exc.message}")
        return tx(f"Portal menolak ({exc.status}): {exc.message}", f"The portal refused ({exc.status}): {exc.message}")
    return str(exc) if exc is not None else tx("kesalahan tidak dikenal", 'unknown error')
