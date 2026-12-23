"""*Kirim edit*: push pending edits and show the outcome."""

from __future__ import annotations

from qgis.PyQt.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..edit.push import change_counts
from ..edit.sync import (
    PushResult,
    SyncTask,
    api_error_text,
    pending_changes,
    push_clone,
    reload_clone_layers,
    remove_local,
)
from ..i18n import tx
from ..offline.clone import (
    open_clone,
    unidentified_rows,
)
from .common import _sync_tasks, client_or_warn, html_escape, is_busy, save_pending_layer_edits, start_sync_task
from .conflict_dialog import ConflictDialog


def unidentified_text(count: int) -> str:
    return (
        tx(
f"{count} fitur tanpa geohub_id tidak ikut dikirim. Isi geohub_id-nya "
        "(mis. dengan ekspresi uuid('WithoutBraces')) agar fitur itu terkirim sebagai fitur baru."
, f"{count} features without geohub_id are not sent. Fill in their geohub_id (e.g. with the expression uuid('WithoutBraces')) to send them as new features.")
    )


def push_summary_text(counts: dict[str, int], held: list[str], unidentified: int = 0) -> str:
    text = (
        tx(
"Kirim edit ke GeoHub?\n\n"
        f"{counts['create']} dibuat / {counts['update']} diubah / {counts['delete']} dihapus"
, f"Push edits to GeoHub?\n\n{counts['create']} created / {counts['update']} changed / {counts['delete']} deleted")
    )
    if held:
        text += tx(f"\n\n{len(held)} fitur ditahan karena masih konflik; selesaikan dulu lewat GeoHub > Konflik….", f"\n\n{len(held)} features are held back by open conflicts; resolve them first via GeoHub > Conflicts….")
    if unidentified:
        text += "\n\n" + unidentified_text(unidentified)
    return text


def start_push(iface, path: str) -> None:
    """*Kirim edit*: save edits, show the summary, push in the background, show the outcome."""
    if is_busy(iface, path):
        return
    parent = iface.mainWindow()
    bar = iface.messageBar()
    meta = open_clone(path)
    if not meta.can_write:
        bar.pushWarning("GeoHub", tx("Clone ini hanya baca; edit tidak dapat dikirim.", 'This clone is read-only; edits cannot be pushed.'))
        return
    if not save_pending_layer_edits(parent, path):
        return
    client = client_or_warn(iface, path)
    if client is None:
        return
    changes, held = pending_changes(path)
    unidentified = unidentified_rows(path)
    if not changes:
        extra = tx(f" {len(held)} fitur ditahan karena masih konflik.", f" {len(held)} features are held back by open conflicts.") if held else ""
        if unidentified:
            bar.pushWarning("GeoHub", tx("Tidak ada edit untuk dikirim.", 'There are no edits to push.') + extra + " " + unidentified_text(unidentified))
        else:
            bar.pushInfo("GeoHub", tx("Tidak ada edit untuk dikirim.", 'There are no edits to push.') + extra)
        return
    answer = QMessageBox.question(
        parent, tx("Kirim edit", 'Push edits'), push_summary_text(change_counts(changes), held, unidentified),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    )  # fmt: skip
    if answer != QMessageBox.StandardButton.Yes:
        return

    def done(result: PushResult | None, error: Exception | None) -> None:
        _sync_tasks.discard(task)
        reload_clone_layers(path)
        if error is not None or result is None:
            bar.pushCritical("GeoHub", tx(f"Kirim edit gagal: {api_error_text(error) if error else tx('kesalahan tidak diketahui', 'unknown error')}", f"Push failed: {api_error_text(error) if error else tx('kesalahan tidak diketahui', 'unknown error')}"))
            return
        if result.conflicts or result.rejected or result.error:
            PushResultDialog(iface, path, result, parent).exec()
        else:
            bar.pushSuccess("GeoHub", tx(f"{len(result.accepted)} edit terkirim ke GeoHub.", f"{len(result.accepted)} edits pushed to GeoHub."))
        if result.unidentified:
            bar.pushWarning("GeoHub", unidentified_text(result.unidentified))

    task = SyncTask(tx(f"Kirim edit {meta.title}", f"Push edits {meta.title}"), lambda feedback: push_clone(path, client, feedback), done)
    start_sync_task(task, path)


class PushResultDialog(QDialog):
    """Push outcome: counts, the stop reason, rejected rows (with *Hapus dari salinan lokal* for denied)."""

    def __init__(self, iface, path: str, result: PushResult, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.path = path
        self.setWindowTitle(tx("Hasil kirim edit", 'Push result'))
        self.denied = [gid for gid, status, _ in result.rejected if status == "denied"]
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            tx(f"{len(result.accepted)} diterima, {len(result.conflicts)} konflik, {len(result.rejected)} ditolak.", f"{len(result.accepted)} accepted, {len(result.conflicts)} conflicts, {len(result.rejected)} rejected.")
        ))  # fmt: skip
        if result.error:
            stop = QLabel(
                tx(
f"Pengiriman berhenti: {html_escape(result.error)}<br>"
                "Edit yang belum terkirim tetap tertunda; kirim lagi untuk melanjutkan."
, f"Push stopped: {html_escape(result.error)}<br>Unsent edits stay pending; push again to continue.")
            )
            stop.setWordWrap(True)
            layout.addWidget(stop)
        if result.conflicts:
            layout.addWidget(QLabel(
                tx(
"Fitur yang konflik tetap tertunda dan sudah dicatat untuk pengelola dataset. "
                "Selesaikan lewat Konflik…."
, 'Conflicting features stay pending and were recorded for the dataset manager. Resolve them via Conflicts….')
            ))  # fmt: skip
        if result.rejected:
            table = QTableWidget(len(result.rejected), 3)
            table.setHorizontalHeaderLabels(["geohub_id", "Status", tx("Pesan server", 'Server message')])
            for i, (gid, status, message) in enumerate(result.rejected):
                for j, value in enumerate((gid, tx("ditolak (akses)", 'rejected (access)') if status == "denied" else tx("galat", 'error'), message)):
                    table.setItem(i, j, QTableWidgetItem(value))
            table.resizeColumnsToContents()
            layout.addWidget(table)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        if self.denied:
            remove = buttons.addButton(tx("Hapus dari salinan lokal", 'Remove from local copy'), QDialogButtonBox.ButtonRole.ActionRole)
            remove.clicked.connect(self._remove_denied)
            self.remove_button = remove
        if result.conflicts:
            conflicts = buttons.addButton(tx("Konflik…", 'Conflicts…'), QDialogButtonBox.ButtonRole.ActionRole)
            conflicts.clicked.connect(lambda: ConflictDialog(self.iface, self.path, self).exec())
        layout.addWidget(buttons)

    def _remove_denied(self) -> None:
        answer = QMessageBox.question(
            self,
            "GeoHub",
            tx(f"Hapus {len(self.denied)} fitur yang ditolak dari salinan lokal? Data di GeoHub tidak berubah.", f"Remove the {len(self.denied)} rejected features from the local copy? Data in GeoHub does not change."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        remove_local(self.path, self.denied)
        reload_clone_layers(self.path)
        self.remove_button.setEnabled(False)
        self.iface.messageBar().pushInfo("GeoHub", tx(f"{len(self.denied)} fitur dihapus dari salinan lokal.", f"{len(self.denied)} features removed from the local copy."))
