"""Connect dialog (*GeoHub > Hubungkan…*), *Clone untuk edit…* and the sync flows.

Sync flows: *Kirim edit*, *Ambil terbaru*, *Konflik…* and *Clone ulang*. The
network work runs in ``SyncTask``s; project and UI changes happen in their
``finished`` callbacks.
"""

from __future__ import annotations

import json
import os

from qgis.core import QgsApplication
from qgis.gui import QgsFileWidget
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..core.push import change_counts
from ..core.urls import is_insecure_url

from .client import ApiError, GeoHubClient
from .clone import (
    CloneCanceled,
    CloneInfo,
    CloneTask,
    add_clone_to_project,
    default_clone_folder,
    open_clone,
    unidentified_rows,
)
from .connection import (
    Connection,
    create_auth_config,
    get_connection,
    remove_auth_config,
    save_connection,
    valid_name,
)
from .sync import (
    ConflictItem,
    PullResult,
    PushResult,
    SyncError,
    SyncTask,
    add_new_layers,
    api_error_text,
    apply_write_access,
    client_for_clone,
    editing_can_be_enabled,
    list_conflicts,
    lock_clone_layers,
    pending_changes,
    project_clone_layers,
    pull_clone,
    push_clone,
    reclone,
    reload_clone_layers,
    remove_clone_from_project,
    remove_local,
    resolve_conflict,
    unlock_clone_layers,
)


INSECURE_URL_WARNING = (
    "Peringatan: URL ini memakai http:// tanpa enkripsi. API key dan data dapat dibaca "
    "di jaringan; gunakan https:// bila portal mendukungnya."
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
        # Non-blocking: plain HTTP is allowed, but the user is told the key is exposed.
        self.insecure_note = QLabel(INSECURE_URL_WARNING)
        self.insecure_note.setWordWrap(True)
        self.insecure_note.setStyleSheet("color: #b35900;")
        self.insecure_note.setVisible(False)
        self.url_edit.textChanged.connect(lambda text: self.insecure_note.setVisible(is_insecure_url(text)))

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._connect)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(self.insecure_note)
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


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------- sync

_sync_tasks: set[SyncTask] = set()  # keeps task wrappers alive until they finish


def _start(task: SyncTask, path: str) -> None:
    task.clone_path = os.path.normcase(os.path.abspath(path))
    _sync_tasks.add(task)
    QgsApplication.taskManager().addTask(task)


def _busy(iface, path: str) -> bool:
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


def _client_or_warn(iface, path: str) -> GeoHubClient | None:
    try:
        return client_for_clone(path)
    except (SyncError, ValueError) as exc:
        iface.messageBar().pushCritical("GeoHub", str(exc))
        return None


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
    if _busy(iface, path):
        return
    parent = iface.mainWindow()
    bar = iface.messageBar()
    meta = open_clone(path)
    if not meta.can_write:
        bar.pushWarning("GeoHub", "Clone ini hanya baca; edit tidak dapat dikirim.")
        return
    if not save_pending_layer_edits(parent, path):
        return
    client = _client_or_warn(iface, path)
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
    _start(task, path)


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
                f"Pengiriman berhenti: {_html(result.error)}<br>"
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


def start_pull(iface, path: str) -> None:
    """*Ambil terbaru*: merge server changes in the background; offer *Aktifkan edit* when writable."""
    if _busy(iface, path):
        return
    parent = iface.mainWindow()
    bar = iface.messageBar()
    if not save_pending_layer_edits(parent, path):
        return
    client = _client_or_warn(iface, path)
    if client is None:
        return
    meta = open_clone(path)
    # No edits while the pull writes the GeoPackage (they could later overwrite what it brings in).
    lock = lock_clone_layers(path)

    def done(result: PullResult | None, error: Exception | None) -> None:
        _sync_tasks.discard(task)
        unlock_clone_layers(lock)
        if isinstance(error, CloneCanceled):
            bar.pushInfo("GeoHub", "Ambil terbaru dibatalkan.")
            return
        if error is not None or result is None:
            bar.pushCritical("GeoHub", f"Ambil terbaru gagal: {api_error_text(error) if error else 'kesalahan tidak diketahui'}")
            return
        kept = reload_clone_layers(path)
        add_new_layers(path, result.new_layers)
        if kept:
            bar.pushWarning(
                "GeoHub",
                f"Layer {', '.join(kept)} masih punya edit yang belum disimpan dan tidak dimuat ulang. "
                "Menyimpannya akan menimpa data terbaru dari server; batalkan edit itu bila tidak diperlukan.",
            )
        text = (
            f"Ambil terbaru selesai: {len(result.upsert)} diperbarui, {len(result.delete)} dihapus, "
            f"{len(result.conflicts)} konflik."
        )
        if result.conflicts:
            bar.pushWarning("GeoHub", text + " Selesaikan konflik lewat GeoHub > Konflik….")
        else:
            bar.pushSuccess("GeoHub", text)
        if editing_can_be_enabled(path):
            answer = QMessageBox.question(
                parent,
                "GeoHub",
                "Dataset ini sekarang bisa Anda edit. Aktifkan edit pada clone ini?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                apply_write_access(path)
                bar.pushSuccess("GeoHub", "Edit diaktifkan.")
        elif result.can_write_before and not result.can_write:
            apply_write_access(path)
            bar.pushWarning("GeoHub", "Anda tidak lagi punya akses tulis; clone dibuat hanya baca.")

    task = SyncTask(f"Ambil terbaru {meta.title}", lambda feedback: pull_clone(path, client, feedback), done)
    _start(task, path)


class ConflictDialog(QDialog):
    """Lists ``geohub_conflicts``; *Milik saya* vs *Server* side by side; resolve per feature."""

    def __init__(self, iface, path: str, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.path = path
        self.items: list[ConflictItem] = []
        self.setWindowTitle("Konflik sinkron")
        self.resize(760, 420)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._show)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Atribut", "Milik saya", "Server"])
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.server_button = QPushButton("Pakai versi server")
        self.mine_button = QPushButton("Pakai versi saya")
        self.server_button.clicked.connect(lambda: self._resolve("server"))
        self.mine_button.clicked.connect(lambda: self._resolve("mine"))
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        actions = QHBoxLayout()
        actions.addWidget(self.server_button)
        actions.addWidget(self.mine_button)
        actions.addStretch(1)
        right = QVBoxLayout()
        right.addWidget(self.table)
        right.addWidget(self.note)
        right.addLayout(actions)
        body = QHBoxLayout()
        body.addWidget(self.list, 1)
        body.addLayout(right, 3)
        layout = QVBoxLayout(self)
        layout.addLayout(body)
        layout.addWidget(close)
        self._load()

    def _load(self) -> None:
        self.items = list_conflicts(self.path)
        self.list.clear()
        for item in self.items:
            source = "kirim" if item.source == "push" else "ambil"
            label = conflict_label(item)
            self.list.addItem(QListWidgetItem(f"{label} ({source})"))
        empty = not self.items
        self.server_button.setEnabled(not empty)
        self.mine_button.setEnabled(not empty)
        if empty:
            self.table.setRowCount(0)
            self.note.setText("Tidak ada konflik.")
        else:
            self.list.setCurrentRow(0)

    def _show(self, index: int) -> None:
        if not 0 <= index < len(self.items):
            return
        item = self.items[index]
        rows = conflict_table(item)
        self.table.setRowCount(len(rows))
        for i, values in enumerate(rows):
            for j, value in enumerate(values):
                self.table.setItem(i, j, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        self.note.setText(f"geohub_id {item.geohub_id}, versi server {item.server.get('version', '?')}")

    def _resolve(self, keep: str) -> None:
        index = self.list.currentRow()
        if not 0 <= index < len(self.items) or _busy(self.iface, self.path):
            return
        if not save_pending_layer_edits(self, self.path):
            return
        try:
            resolve_conflict(self.path, self.items[index].geohub_id, keep)  # type: ignore[arg-type]
        except (SyncError, RuntimeError, OSError) as exc:
            QMessageBox.critical(self, "GeoHub", str(exc))
            return
        reload_clone_layers(self.path)
        self._load()


def conflict_label(item: ConflictItem) -> str:
    props = (item.mine.attrs if item.mine else None) or item.server.get("properties") or {}
    for key in ("nama", "name", "Nama", "Name"):
        if props.get(key):
            return str(props[key])
    return item.geohub_id[:8]


def conflict_table(item: ConflictItem) -> list[tuple[str, str, str]]:
    """(attribute, mine, server) rows for the side-by-side view; geometry first."""
    deleted = "(dihapus)"
    server_props = item.server.get("properties") or {}
    mine_props = item.mine.attrs if item.mine else {}
    server_geom = item.server.get("geometry")
    mine_geom = item.mine.geometry if item.mine else None
    rows = [(
        "Geometri",
        deleted if item.mine is None else _geom_text(mine_geom),
        deleted if item.server.get("deleted") else _geom_text(server_geom),
    )]  # fmt: skip
    for key in sorted(set(mine_props) | set(server_props)):
        if item.mine is None:
            mine = deleted
        elif key not in mine_props:
            mine = "(tidak ada di clone)"  # kept as is on the server by either choice
        else:
            mine = _value_text(mine_props[key])
        server = deleted if item.server.get("deleted") else _value_text(server_props.get(key))
        rows.append((key, mine, server))
    return rows


def _geom_text(geom: dict | None) -> str:
    if not geom:
        return "(tanpa geometri)"
    text = json.dumps(geom.get("coordinates"))
    return f"{geom.get('type')} {text[:60]}{'…' if len(text) > 60 else ''}"


def _value_text(value) -> str:
    return "" if value is None else str(value)


def start_reclone(iface, path: str, on_done=None) -> None:
    """*Clone ulang*: rebuild the GeoPackage from the server, carrying pending edits over."""
    if _busy(iface, path):
        return
    parent = iface.mainWindow()
    bar = iface.messageBar()
    if not save_pending_layer_edits(parent, path):
        return
    client = _client_or_warn(iface, path)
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
    _start(task, path)


def show_conflicts(iface, path: str) -> None:
    ConflictDialog(iface, path, iface.mainWindow()).exec()
