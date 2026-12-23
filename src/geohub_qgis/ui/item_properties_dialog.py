"""*Properti…*: a portal item's details, with its title, description, tags and favourite editable."""

from __future__ import annotations

from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ..i18n import tx
from ..item_info import (
    PERMISSION_LABELS,
    access_label,
    changed_fields,
    format_count,
    format_extent,
    parse_tags,
    permission_at_least,
    title_of,
    type_label,
)
from ..network import make_client
from ..settings import Connection
from .common import error_text, run_in_background


class ItemPropertiesDialog(QDialog):
    """Loads ``GET /api/assets/{id}`` in the background, then shows it.

    Editing needs *edit* permission; *Berbagi…* needs *manage*. ``saved`` is
    True once something was written to the portal.
    """

    def __init__(self, connection: Connection, asset_id: str, actions, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tx("Properti item GeoHub", 'GeoHub item properties'))
        self.setMinimumWidth(480)
        self.connection = connection
        self.asset_id = asset_id
        self.actions = actions
        self.asset: dict = {}
        self.saved = False

        self.status = QLabel(tx("Memuat…", 'Loading…'))
        self.title_edit = QLineEdit()
        self.description_edit = QPlainTextEdit()
        self.description_edit.setFixedHeight(90)
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText(tx("tag dipisah koma", 'comma-separated tags'))
        self.favorite_box = QCheckBox(tx("Favorit", 'Favorite'))
        self.info = {key: QLabel("-") for key in ("type", "owner", "access", "permission", "count", "extent", "dates", "id")}
        for label in self.info.values():
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setWordWrap(True)

        form = QFormLayout()
        form.addRow(tx("Judul", 'Title'), self.title_edit)
        form.addRow(tx("Deskripsi", 'Description'), self.description_edit)
        form.addRow(tx("Tag", 'Tags'), self.tags_edit)
        form.addRow("", self.favorite_box)
        for key, text in (
            ("type", tx("Tipe", 'Type')),
            ("owner", tx("Pemilik", 'Owner')),
            ("access", tx("Akses", 'Access')),
            ("permission", tx("Izin Anda", 'Your permission')),
            ("count", tx("Jumlah fitur", 'Feature count')),
            ("extent", "Extent (WGS 84)"),
            ("dates", tx("Dibuat / diubah", 'Created / changed')),
            ("id", "ID"),
        ):
            form.addRow(text, self.info[key])

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
        self.save_button = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        self.share_button = QPushButton(tx("Berbagi…", 'Share…'))
        self.portal_button = QPushButton(tx("Buka di portal", 'Open in portal'))
        self.buttons.addButton(self.share_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.buttons.addButton(self.portal_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        self.share_button.clicked.connect(self._share)
        self.portal_button.clicked.connect(lambda: actions.open_in_portal(connection, asset_id))

        layout = QVBoxLayout(self)
        layout.addWidget(self.status)
        layout.addLayout(form)
        layout.addWidget(self.buttons)

        self._set_editable(False)
        self.share_button.setEnabled(False)
        self._load()

    # ------------------------------------------------------------ load

    def _load(self) -> None:
        client = make_client(self.connection.base_url, self.connection.authcfg)
        run_in_background(tx(f"GeoHub: properti {self.asset_id}", f"GeoHub: properties {self.asset_id}"), lambda: client.asset(self.asset_id), self._loaded)

    def _loaded(self, asset, error) -> None:
        if sip.isdeleted(self):
            return
        if error is not None or not isinstance(asset, dict):
            self.status.setText(tx(f"Gagal memuat item: {error_text(error)}", f"Failed to load the item: {error_text(error)}"))
            return
        self.show_asset(asset)

    def show_asset(self, asset: dict) -> None:
        self.asset = asset
        self.status.setText(f"<b>{title_of(asset)}</b>")
        self.title_edit.setText(asset.get("title") or "")
        self.description_edit.setPlainText(asset.get("description") or "")
        self.tags_edit.setText(", ".join(asset.get("tags") or []))
        self.favorite_box.setChecked(bool(asset.get("favorited")))
        self.info["type"].setText(type_label(asset))
        self.info["owner"].setText(asset.get("owner") or "-")
        self.info["access"].setText(access_label(asset))
        self.info["permission"].setText(PERMISSION_LABELS.get(asset.get("permission", ""), "-"))
        self.info["count"].setText(format_count(asset.get("feature_count")))
        self.info["extent"].setText(format_extent(asset.get("extent")))
        self.info["dates"].setText(f"{str(asset.get('created', '-'))[:10]} / {str(asset.get('modified', '-'))[:10]}")
        self.info["id"].setText(str(asset.get("id", self.asset_id)))
        self._set_editable(permission_at_least(asset, "edit"))
        self.favorite_box.setEnabled(True)
        self.share_button.setEnabled(permission_at_least(asset, "manage"))

    def _set_editable(self, editable: bool) -> None:
        for widget in (self.title_edit, self.tags_edit):
            widget.setReadOnly(not editable)
        self.description_edit.setReadOnly(not editable)
        self.favorite_box.setEnabled(editable)
        self.save_button.setEnabled(bool(self.asset))

    # ------------------------------------------------------------ actions

    def _save(self) -> None:
        if not self.asset:
            return
        fields: dict = {}
        if permission_at_least(self.asset, "edit"):
            try:
                fields = changed_fields(
                    self.asset,
                    self.title_edit.text(),
                    self.description_edit.toPlainText(),
                    parse_tags(self.tags_edit.text()),
                )
            except ValueError as exc:
                QMessageBox.warning(self, "GeoHub", str(exc))
                return
        favorite = self.favorite_box.isChecked()
        favorite_changed = favorite != bool(self.asset.get("favorited"))
        if not fields and not favorite_changed:
            self.accept()
            return
        client = make_client(self.connection.base_url, self.connection.authcfg)
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if fields:
                client.update_asset(self.asset_id, **fields)
                self.saved = True
            if favorite_changed:
                client.set_favorite(self.asset_id, favorite)
                self.saved = True
        except Exception as exc:  # noqa: BLE001 - shown to the user
            QGuiApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "GeoHub", tx(f"Gagal menyimpan: {error_text(exc)}", f"Failed to save: {error_text(exc)}"))
            return
        QGuiApplication.restoreOverrideCursor()
        self.accept()

    def _share(self) -> None:
        self.actions.sharing(self.connection, self.asset_id)
        self.status.setText(tx("Memuat…", 'Loading…'))
        self._load()
