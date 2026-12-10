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
from ..offline.clone import (
    open_clone,
    unidentified_rows,
)
from .common import _sync_tasks, client_or_warn, html_escape, is_busy, save_pending_layer_edits, start_sync_task
from .conflict_dialog import ConflictDialog


def unidentified_text(count: int) -> str:
    return (
        f"{count} fitur tanpa geohub_id tidak ikut dikirim. Isi geohub_id-nya "
        "(mis. dengan ekspresi uuid('WithoutBraces')) agar fitur itu terkirim sebagai fitur baru."
    )


def push_summary_text(counts: dict[str, int], held: list[str], unidentified: int = 0) -> str:
    text = (
        "Kirim edit ke GeoHub?\n\n"
        f"{counts['create']} dibuat / {counts['update']} diubah / {counts['delete']} dihapus"
    )
    if held:
        text += f"\n\n{len(held)} fitur ditahan karena masih konflik; selesaikan dulu lewat GeoHub > Konflik…."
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
        bar.pushWarning("GeoHub", "Clone ini hanya baca; edit tidak dapat dikirim.")
        return
    if not save_pending_layer_edits(parent, path):
        return
    client = client_or_warn(iface, path)
    if client is None:
        return
    changes, held = pending_changes(path)
    unidentified = unidentified_rows(path)
    if not changes:
        extra = f" {len(held)} fitur ditahan karena masih konflik." if held else ""
        if unidentified:
            bar.pushWarning("GeoHub", "Tidak ada edit untuk dikirim." + extra + " " + unidentified_text(unidentified))
        else:
            bar.pushInfo("GeoHub", "Tidak ada edit untuk dikirim." + extra)
        return
    answer = QMessageBox.question(
        parent, "Kirim edit", push_summary_text(change_counts(changes), held, unidentified),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    )  # fmt: skip
    if answer != QMessageBox.StandardButton.Yes:
        return

    def done(result: PushResult | None, error: Exception | None) -> None:
        _sync_tasks.discard(task)
        reload_clone_layers(path)
        if error is not None or result is None:
            bar.pushCritical("GeoHub", f"Kirim edit gagal: {api_error_text(error) if error else 'kesalahan tidak diketahui'}")
            return
        if result.conflicts or result.rejected or result.error:
            PushResultDialog(iface, path, result, parent).exec()
        else:
            bar.pushSuccess("GeoHub", f"{len(result.accepted)} edit terkirim ke GeoHub.")
        if result.unidentified:
            bar.pushWarning("GeoHub", unidentified_text(result.unidentified))

    task = SyncTask(f"Kirim edit {meta.title}", lambda feedback: push_clone(path, client, feedback), done)
    start_sync_task(task, path)


class PushResultDialog(QDialog):
    """Push outcome: counts, the stop reason, rejected rows (with *Hapus dari salinan lokal* for denied)."""

    def __init__(self, iface, path: str, result: PushResult, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.path = path
        self.setWindowTitle("Hasil kirim edit")
        self.denied = [gid for gid, status, _ in result.rejected if status == "denied"]
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f"{len(result.accepted)} diterima, {len(result.conflicts)} konflik, {len(result.rejected)} ditolak."
        ))  # fmt: skip
        if result.error:
            stop = QLabel(
                f"Pengiriman berhenti: {html_escape(result.error)}<br>"
                "Edit yang belum terkirim tetap tertunda; kirim lagi untuk melanjutkan."
            )
            stop.setWordWrap(True)
            layout.addWidget(stop)
        if result.conflicts:
            layout.addWidget(QLabel(
                "Fitur yang konflik tetap tertunda dan sudah dicatat untuk pengelola dataset. "
                "Selesaikan lewat Konflik…."
            ))  # fmt: skip
        if result.rejected:
            table = QTableWidget(len(result.rejected), 3)
            table.setHorizontalHeaderLabels(["geohub_id", "Status", "Pesan server"])
            for i, (gid, status, message) in enumerate(result.rejected):
                for j, value in enumerate((gid, "ditolak (akses)" if status == "denied" else "galat", message)):
                    table.setItem(i, j, QTableWidgetItem(value))
            table.resizeColumnsToContents()
            layout.addWidget(table)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        if self.denied:
            remove = buttons.addButton("Hapus dari salinan lokal", QDialogButtonBox.ButtonRole.ActionRole)
            remove.clicked.connect(self._remove_denied)
            self.remove_button = remove
        if result.conflicts:
            conflicts = buttons.addButton("Konflik…", QDialogButtonBox.ButtonRole.ActionRole)
            conflicts.clicked.connect(lambda: ConflictDialog(self.iface, self.path, self).exec())
        layout.addWidget(buttons)

    def _remove_denied(self) -> None:
        answer = QMessageBox.question(
            self,
            "GeoHub",
            f"Hapus {len(self.denied)} fitur yang ditolak dari salinan lokal? Data di GeoHub tidak berubah.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        remove_local(self.path, self.denied)
        reload_clone_layers(self.path)
        self.remove_button.setEnabled(False)
        self.iface.messageBar().pushInfo("GeoHub", f"{len(self.denied)} fitur dihapus dari salinan lokal.")
