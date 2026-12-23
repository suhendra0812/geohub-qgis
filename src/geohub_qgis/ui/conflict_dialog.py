"""*Konflik…*: compare *Milik saya* with *Server* and resolve per feature."""

from __future__ import annotations

import json

from qgis.PyQt.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..edit.sync import (
    ConflictItem,
    SyncError,
    list_conflicts,
    reload_clone_layers,
    resolve_conflict,
)
from ..i18n import tx
from .common import is_busy, save_pending_layer_edits


class ConflictDialog(QDialog):
    """Lists ``geohub_conflicts``; *Milik saya* vs *Server* side by side; resolve per feature."""

    def __init__(self, iface, path: str, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.path = path
        self.items: list[ConflictItem] = []
        self.setWindowTitle(tx("Konflik sinkron", 'Sync conflicts'))
        self.resize(760, 420)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._show)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tx("Atribut", 'Attribute'), tx("Milik saya", 'Mine'), "Server"])
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.server_button = QPushButton(tx("Pakai versi server", 'Use server version'))
        self.mine_button = QPushButton(tx("Pakai versi saya", 'Use my version'))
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
            self.note.setText(tx("Tidak ada konflik.", 'No conflicts.'))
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
        self.note.setText(tx(f"geohub_id {item.geohub_id}, versi server {item.server.get('version', '?')}", f"geohub_id {item.geohub_id}, server version {item.server.get('version', '?')}"))

    def _resolve(self, keep: str) -> None:
        index = self.list.currentRow()
        if not 0 <= index < len(self.items) or is_busy(self.iface, self.path):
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
    for key in ("nama", "name", tx("Nama", 'Name'), "Name"):
        if props.get(key):
            return str(props[key])
    return item.geohub_id[:8]


def conflict_table(item: ConflictItem) -> list[tuple[str, str, str]]:
    """(attribute, mine, server) rows for the side-by-side view; geometry first."""
    deleted = tx("(dihapus)", "(deleted)")
    server_props = item.server.get("properties") or {}
    mine_props = item.mine.attrs if item.mine else {}
    server_geom = item.server.get("geometry")
    mine_geom = item.mine.geometry if item.mine else None
    rows = [(
        tx("Geometri", 'Geometry'),
        deleted if item.mine is None else _geom_text(mine_geom),
        deleted if item.server.get("deleted") else _geom_text(server_geom),
    )]  # fmt: skip
    for key in sorted(set(mine_props) | set(server_props)):
        if item.mine is None:
            mine = deleted
        elif key not in mine_props:
            mine = tx("(tidak ada di clone)", '(not in the clone)')  # kept as is on the server by either choice
        else:
            mine = _value_text(mine_props[key])
        server = deleted if item.server.get("deleted") else _value_text(server_props.get(key))
        rows.append((key, mine, server))
    return rows


def _geom_text(geom: dict | None) -> str:
    if not geom:
        return tx("(tanpa geometri)", '(no geometry)')
    text = json.dumps(geom.get("coordinates"))
    return f"{geom.get('type')} {text[:60]}{'…' if len(text) > 60 else ''}"


def _value_text(value) -> str:
    return "" if value is None else str(value)


def show_conflicts(iface, path: str) -> None:
    ConflictDialog(iface, path, iface.mainWindow()).exec()
