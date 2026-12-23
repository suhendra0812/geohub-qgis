"""*Berbagi…*: an item's access level (private, organisation, public) and its shares with teams and users."""

from __future__ import annotations

from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from ..i18n import tx
from ..item_info import ACCESS_LABELS, PERMISSION_LABELS, permission_at_least, share_label, title_of
from ..network import make_client
from ..settings import Connection
from .common import error_text, run_in_background

ROLE = Qt.ItemDataRole.UserRole


class SharingDialog(QDialog):
    """Loads the item, its shares and the visible teams in the background.

    Every change is sent at once (access on *Terapkan*, shares on
    *Bagikan*/*Hapus*). Needs *manage* permission; ``saved`` is True once
    something was changed on the portal.
    """

    def __init__(self, connection: Connection, asset_id: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tx("Berbagi item GeoHub", 'Share GeoHub item'))
        self.setMinimumWidth(460)
        self.connection = connection
        self.asset_id = asset_id
        self.client = make_client(connection.base_url, connection.authcfg)
        self.asset: dict = {}
        self.saved = False

        self.status = QLabel(tx("Memuat…", 'Loading…'))
        self.status.setWordWrap(True)

        access_box = QGroupBox(tx("Siapa yang bisa melihat", 'Who can see it'))
        self.access_group = QButtonGroup(self)
        access_layout = QVBoxLayout(access_box)
        self.access_buttons: dict[str, QRadioButton] = {}
        for value, label in ACCESS_LABELS.items():
            button = QRadioButton(label)
            self.access_group.addButton(button)
            self.access_buttons[value] = button
            access_layout.addWidget(button)
        self.apply_access_button = QPushButton(tx("Terapkan akses", 'Apply access'))
        self.apply_access_button.clicked.connect(self._apply_access)
        access_layout.addWidget(self.apply_access_button)

        shares_box = QGroupBox(tx("Dibagikan ke tim dan pengguna", 'Shared with teams and users'))
        self.shares_list = QListWidget()
        self.remove_button = QPushButton(tx("Hapus berbagi", 'Remove share'))
        self.remove_button.clicked.connect(self._remove_share)
        self.team_combo = QComboBox()
        self.permission_combo = QComboBox()
        for value, label in PERMISSION_LABELS.items():
            self.permission_combo.addItem(label, value)
        self.add_button = QPushButton(tx("Bagikan", 'Share'))
        self.add_button.clicked.connect(self._add_share)
        add_row = QHBoxLayout()
        add_row.addWidget(QLabel(tx("Tim", 'Team')))
        add_row.addWidget(self.team_combo, 1)
        add_row.addWidget(self.permission_combo)
        add_row.addWidget(self.add_button)
        shares_layout = QVBoxLayout(shares_box)
        shares_layout.addWidget(self.shares_list)
        shares_layout.addWidget(self.remove_button)
        shares_layout.addLayout(add_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.status)
        layout.addWidget(access_box)
        layout.addWidget(shares_box)
        layout.addWidget(buttons)
        self._set_enabled(False)
        self._load()

    # ------------------------------------------------------------ load

    def _load(self) -> None:
        client, asset_id = self.client, self.asset_id

        def work():
            asset = client.asset(asset_id)
            if not permission_at_least(asset, "manage"):
                return asset, [], []
            return asset, client.shares(asset_id), client.teams()

        run_in_background(tx(f"GeoHub: berbagi {asset_id}", f"GeoHub: sharing {asset_id}"), work, self._loaded)

    def _loaded(self, result, error) -> None:
        if sip.isdeleted(self):
            return
        if error is not None or result is None:
            self.status.setText(tx(f"Gagal memuat: {error_text(error)}", f"Failed to load: {error_text(error)}"))
            return
        asset, shares, teams = result
        self.asset = asset
        manage = permission_at_least(asset, "manage")
        note = "" if manage else tx("<br>Hanya pengelola item yang dapat mengubah berbagi.", '<br>Only managers of the item can change sharing.')
        self.status.setText(f"<b>{title_of(asset)}</b>{note}")
        button = self.access_buttons.get(asset.get("access", ""))
        if button is not None:
            button.setChecked(True)
        self.shares_list.clear()
        for share in shares:
            item = QListWidgetItem(share_label(share))
            item.setData(ROLE, (share.get("principal_type"), share.get("principal_id")))
            self.shares_list.addItem(item)
        self.team_combo.clear()
        for team in teams:
            self.team_combo.addItem(team.get("name") or team.get("id"), team.get("id"))
        self._set_enabled(manage)

    def _set_enabled(self, enabled: bool) -> None:
        for widget in (*self.access_buttons.values(), self.apply_access_button, self.shares_list, self.remove_button):
            widget.setEnabled(enabled)
        has_teams = self.team_combo.count() > 0
        for widget in (self.team_combo, self.permission_combo, self.add_button):
            widget.setEnabled(enabled and has_teams)

    # ------------------------------------------------------------ changes

    def _call(self, work) -> bool:
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            work()
        except Exception as exc:  # noqa: BLE001 - shown to the user
            QGuiApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "GeoHub", tx(f"Gagal: {error_text(exc)}", f"Failed: {error_text(exc)}"))
            return False
        QGuiApplication.restoreOverrideCursor()
        self.saved = True
        self._set_enabled(False)
        self.status.setText(tx("Memuat…", 'Loading…'))
        self._load()
        return True

    def _apply_access(self) -> None:
        access = next((value for value, button in self.access_buttons.items() if button.isChecked()), None)
        if access is None or access == self.asset.get("access"):
            return
        if access == "public":
            answer = QMessageBox.question(
                self, "GeoHub", tx("Jadikan item ini publik? Siapa pun, termasuk yang tidak masuk, dapat melihatnya.", 'Make this item public? Anyone, including people not signed in, can see it.')
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._call(lambda: self.client.update_asset(self.asset_id, access=access))

    def _add_share(self) -> None:
        team_id = self.team_combo.currentData()
        if not team_id:
            return
        permission = self.permission_combo.currentData()
        self._call(lambda: self.client.put_share(self.asset_id, "team", team_id, permission))

    def _remove_share(self) -> None:
        item = self.shares_list.currentItem()
        if item is None:
            return
        principal_type, principal_id = item.data(ROLE)
        self._call(lambda: self.client.delete_share(self.asset_id, principal_type, principal_id))
