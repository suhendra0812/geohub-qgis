"""Helpers shared by the sync flows: the running-task registry and pre-flight checks."""

from __future__ import annotations

import os

from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import (
    QMessageBox,
)

from geohub_client import GeoHubClient

from ..edit.sync import (
    SyncError,
    SyncTask,
    client_for_clone,
    project_clone_layers,
)


def html_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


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
        iface.messageBar().pushWarning("GeoHub", "Proses sinkron lain untuk clone ini masih berjalan; tunggu sampai selesai.")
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
        "Ada edit yang belum disimpan di layer clone ini. Simpan edit sekarang?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    )
    if answer != QMessageBox.StandardButton.Yes:
        return False
    for layer in layers:
        if not layer.commitChanges(False):
            QMessageBox.critical(
                parent, "GeoHub", f"Edit layer {layer.name()} gagal disimpan:\n" + "\n".join(layer.commitErrors())
            )
            return False
    return True


def client_or_warn(iface, path: str) -> GeoHubClient | None:
    try:
        return client_for_clone(path)
    except (SyncError, ValueError) as exc:
        iface.messageBar().pushCritical("GeoHub", str(exc))
        return None
