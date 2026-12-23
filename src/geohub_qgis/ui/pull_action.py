"""*Ambil terbaru*: merge server changes into the clone in the background."""

from __future__ import annotations

from qgis.PyQt.QtWidgets import (
    QMessageBox,
)

from ..edit.sync import (
    PullResult,
    SyncTask,
    add_new_layers,
    api_error_text,
    apply_write_access,
    editing_can_be_enabled,
    lock_clone_layers,
    pull_clone,
    reload_clone_layers,
    unlock_clone_layers,
)
from ..i18n import tx
from ..offline.clone import (
    CloneCanceled,
    open_clone,
)
from .common import _sync_tasks, client_or_warn, is_busy, save_pending_layer_edits, start_sync_task


def start_pull(iface, path: str) -> None:
    """*Ambil terbaru*: merge server changes in the background; offer *Aktifkan edit* when writable."""
    if is_busy(iface, path):
        return
    parent = iface.mainWindow()
    bar = iface.messageBar()
    if not save_pending_layer_edits(parent, path):
        return
    client = client_or_warn(iface, path)
    if client is None:
        return
    meta = open_clone(path)
    # No edits while the pull writes the GeoPackage (they could later overwrite what it brings in).
    lock = lock_clone_layers(path)

    def done(result: PullResult | None, error: Exception | None) -> None:
        _sync_tasks.discard(task)
        unlock_clone_layers(lock)
        if isinstance(error, CloneCanceled):
            bar.pushInfo("GeoHub", tx("Ambil terbaru dibatalkan.", 'Pull canceled.'))
            return
        if error is not None or result is None:
            bar.pushCritical("GeoHub", tx(f"Ambil terbaru gagal: {api_error_text(error) if error else tx('kesalahan tidak diketahui', 'unknown error')}", f"Pull failed: {api_error_text(error) if error else tx('kesalahan tidak diketahui', 'unknown error')}"))
            return
        kept = reload_clone_layers(path)
        add_new_layers(path, result.new_layers)
        if kept:
            bar.pushWarning(
                "GeoHub",
                tx(
f"Layer {', '.join(kept)} masih punya edit yang belum disimpan dan tidak dimuat ulang. "
                "Menyimpannya akan menimpa data terbaru dari server; batalkan edit itu bila tidak diperlukan."
, f"Layer {', '.join(kept)} still has unsaved edits and was not reloaded. Saving them would overwrite the newer server data; discard them if you do not need them."),
            )
        text = (
            tx(
f"Ambil terbaru selesai: {len(result.upsert)} diperbarui, {len(result.delete)} dihapus, "
            f"{len(result.conflicts)} konflik."
, f"Pull finished: {len(result.upsert)} updated, {len(result.delete)} deleted, {len(result.conflicts)} conflicts.")
        )
        if result.conflicts:
            bar.pushWarning("GeoHub", text + tx(" Selesaikan konflik lewat GeoHub > Konflik….", ' Resolve conflicts via GeoHub > Conflicts….'))
        else:
            bar.pushSuccess("GeoHub", text)
        if editing_can_be_enabled(path):
            answer = QMessageBox.question(
                parent,
                "GeoHub",
                tx("Dataset ini sekarang bisa Anda edit. Aktifkan edit pada clone ini?", 'You can now edit this dataset. Enable editing on this clone?'),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                apply_write_access(path)
                bar.pushSuccess("GeoHub", tx("Edit diaktifkan.", 'Editing enabled.'))
        elif result.can_write_before and not result.can_write:
            apply_write_access(path)
            bar.pushWarning("GeoHub", tx("Anda tidak lagi punya akses tulis; clone dibuat hanya baca.", 'You no longer have write access; the clone is now read-only.'))

    task = SyncTask(tx(f"Ambil terbaru {meta.title}", f"Pull latest {meta.title}"), lambda feedback: pull_clone(path, client, feedback), done)
    start_sync_task(task, path)
