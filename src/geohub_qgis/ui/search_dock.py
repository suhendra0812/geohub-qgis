"""*Cari di GeoHub*: a dock that searches a portal's content and acts on the results."""

from __future__ import annotations

from qgis.gui import QgsDockWidget
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tx
from ..item_info import can_add_to_map, can_clone, is_map, summary_line, title_of
from ..layer_source import prefer_tiles
from ..network import make_client
from ..settings import Connection, get_connection, load_connections
from .common import error_text, run_in_background
from .item_actions import ItemActions

ROLE = Qt.ItemDataRole.UserRole
TYPES = (("Dataset", "dataset"), (tx("Semua tipe", 'All types'), None), (tx("Peta", 'Maps'), "map"), (tx("Aplikasi", 'Apps'), "app"))
RESULT_LIMIT = 100


class SearchDock(QgsDockWidget):
    def __init__(self, actions: ItemActions, parent=None):
        super().__init__(tx("Cari di GeoHub", 'Search GeoHub'), parent)
        self.setObjectName("GeoHubSearchDock")
        self.actions = actions
        self._generation = 0  # drops answers to searches that were superseded

        self.connection_combo = QComboBox()
        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText(tx("Kata kunci (judul, deskripsi, tag)", 'Keywords (title, description, tags)'))
        self.query_edit.setClearButtonEnabled(True)
        self.type_combo = QComboBox()
        for label, value in TYPES:
            self.type_combo.addItem(label, value)
        self.search_button = QPushButton(tx("Cari", 'Search'))
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.results = QListWidget()
        self.results.setWordWrap(True)

        self.add_button = QPushButton(tx("Tambahkan ke peta", 'Add to map'))
        self.alt_add_button = QPushButton(tx("Sebagai tile", 'As tiles'))
        self.clone_button = QPushButton("Clone…")
        self.properties_button = QPushButton(tx("Properti…", 'Properties…'))
        self.portal_button = QPushButton(tx("Buka di portal", 'Open in portal'))

        top = QHBoxLayout()
        top.addWidget(self.query_edit, 1)
        top.addWidget(self.search_button)
        filters = QHBoxLayout()
        filters.addWidget(self.connection_combo, 1)
        filters.addWidget(self.type_combo)
        actions_row = QHBoxLayout()
        for button in (self.add_button, self.alt_add_button, self.clone_button, self.properties_button, self.portal_button):
            actions_row.addWidget(button)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.addLayout(filters)
        layout.addLayout(top)
        layout.addWidget(self.status)
        layout.addWidget(self.results, 1)
        layout.addLayout(actions_row)
        self.setWidget(body)

        self.search_button.clicked.connect(self.search)
        self.query_edit.returnPressed.connect(self.search)
        self.results.currentItemChanged.connect(lambda *_: self._update_buttons())
        self.results.itemDoubleClicked.connect(lambda _item: self._default_action())
        self.add_button.clicked.connect(lambda: self._with_selection(self.actions.add_to_map, by_asset=True))
        self.alt_add_button.clicked.connect(self._add_other_form)
        self.clone_button.clicked.connect(lambda: self._with_selection(self.actions.clone, by_asset=True))
        self.properties_button.clicked.connect(lambda: self._with_selection(self.actions.properties))
        self.portal_button.clicked.connect(lambda: self._with_selection(self.actions.open_in_portal))
        self.visibilityChanged.connect(lambda visible: visible and self.reload_connections())
        self.reload_connections()
        self._update_buttons()

    # ------------------------------------------------------------ connections

    def reload_connections(self) -> None:
        current = self.connection_combo.currentData()
        self.connection_combo.clear()
        for connection in load_connections():
            if connection.authcfg:
                self.connection_combo.addItem(connection.name, connection.name)
        index = self.connection_combo.findData(current)
        if index >= 0:
            self.connection_combo.setCurrentIndex(index)
        if self.connection_combo.count() == 0:
            self.status.setText(tx("Belum ada koneksi yang masuk. Pakai GeoHub > Hubungkan… dulu.", 'No signed-in connection. Use GeoHub > Connect… first.'))
        self.search_button.setEnabled(self.connection_combo.count() > 0)

    def _connection(self) -> Connection | None:
        name = self.connection_combo.currentData()
        return get_connection(name) if name else None

    # ------------------------------------------------------------ search

    def search(self) -> None:
        connection = self._connection()
        if connection is None or not connection.authcfg:
            self.reload_connections()
            return
        self._generation += 1
        generation = self._generation
        text, asset_type = self.query_edit.text(), self.type_combo.currentData()
        client = make_client(connection.base_url, connection.authcfg)
        self.status.setText(tx("Mencari…", 'Searching…'))
        self.results.clear()
        self._update_buttons()
        run_in_background(
            tx(f"GeoHub: cari {text!r}", f"GeoHub: search {text!r}"),
            lambda: client.search(text, asset_type=asset_type, limit=RESULT_LIMIT),
            lambda result, error: self._show(generation, connection.name, result, error),
        )

    def _show(self, generation: int, connection_name: str, assets, error) -> None:
        if sip.isdeleted(self) or generation != self._generation:
            return
        if error is not None:
            self.status.setText(tx(f"Pencarian gagal: {error_text(error)}", f"Search failed: {error_text(error)}"))
            return
        assets = assets or []
        more = tx(" (ditampilkan 100 teratas; persempit kata kunci)", ' (top 100 shown; narrow your keywords)') if len(assets) >= RESULT_LIMIT else ""
        self.status.setText(f"{len(assets)} hasil{more}" if assets else tx("Tidak ada hasil.", 'No results.'))
        for asset in assets:
            item = QListWidgetItem(f"{title_of(asset)}\n{summary_line(asset)}")
            item.setToolTip(asset.get("description") or title_of(asset))
            item.setData(ROLE, (connection_name, asset))
            self.results.addItem(item)
        self._update_buttons()

    # ------------------------------------------------------------ actions

    def _selected(self) -> tuple[Connection, dict] | None:
        item = self.results.currentItem()
        if item is None:
            return None
        connection_name, asset = item.data(ROLE)
        connection = get_connection(connection_name)
        return (connection, asset) if connection is not None else None

    def _update_buttons(self) -> None:
        selected = self._selected()
        asset = selected[1] if selected else {}
        addable = bool(selected) and can_add_to_map(asset)
        is_a_map = bool(selected) and is_map(asset)
        self.add_button.setEnabled(addable or is_a_map)
        self.add_button.setText(tx("Buka peta", 'Open map') if is_a_map else tx("Tambahkan ke peta", 'Add to map'))
        self.alt_add_button.setEnabled(addable)
        self.alt_add_button.setText(tx("Sebagai layer fitur", 'As feature layer') if prefer_tiles(asset) else tx("Sebagai tile", 'As tiles'))
        self.clone_button.setEnabled(bool(selected) and can_clone(asset))
        self.properties_button.setEnabled(bool(selected))
        self.portal_button.setEnabled(bool(selected))

    def _with_selection(self, action, by_asset: bool = False) -> None:
        selected = self._selected()
        if selected is None:
            return
        connection, asset = selected
        action(connection, asset if by_asset else asset["id"])

    def _add_other_form(self) -> None:
        """Add the dataset in the form the default did not pick (feature layer vs vector tiles)."""
        selected = self._selected()
        if selected is not None:
            connection, asset = selected
            self.actions.add_to_map(connection, asset, tiles=not prefer_tiles(asset))

    def _default_action(self) -> None:
        selected = self._selected()
        if selected is None:
            return
        if can_add_to_map(selected[1]) or is_map(selected[1]):
            self._with_selection(self.actions.add_to_map, by_asset=True)
        else:
            self._with_selection(self.actions.properties)
