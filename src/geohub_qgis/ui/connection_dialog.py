"""*GeoHub > Hubungkan…*: add or update a connection after checking the API key."""

from __future__ import annotations

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from geohub_client import ApiError
from geohub_client.urls import is_insecure_url

from ..i18n import tx
from ..layer_auth import rekey_project_layers
from ..network import make_client
from ..settings import (
    Connection,
    create_auth_config,
    get_connection,
    remove_auth_config,
    save_connection,
    valid_name,
)

INSECURE_URL_WARNING = (
    tx(
"Peringatan: URL ini memakai http:// tanpa enkripsi. API key dan data dapat dibaca "
    "di jaringan; gunakan https:// bila portal mendukungnya."
, 'Warning: this URL uses unencrypted http://. The API key and data can be read on the network; use https:// if the portal supports it.')
)


class ConnectDialog(QDialog):
    """Asks for name, portal URL and API key; verifies them with GET /api/me before saving.

    The key goes straight to the QGIS Auth Manager; only the auth config id is
    stored in QgsSettings. With ``existing`` (signing in again after *Keluar*)
    the name and URL are filled in and only the key is asked for.
    """

    def __init__(self, parent=None, existing: Connection | None = None):
        super().__init__(parent)
        self.setWindowTitle(tx("Masuk ke GeoHub", 'Sign in to GeoHub') if existing else tx("Hubungkan ke GeoHub", 'Connect to GeoHub'))
        self.connection: Connection | None = None
        self.display_name = ""
        self.rekeyed_layers = 0

        self.name_edit = QLineEdit()
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://geohub.contoh.id")
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("ghk_…")

        if existing is not None:
            self.name_edit.setText(existing.name)
            self.name_edit.setReadOnly(True)
            self.url_edit.setText(existing.base_url)

        form = QFormLayout()
        form.addRow(tx("Nama koneksi", 'Connection name'), self.name_edit)
        form.addRow(tx("URL portal", 'Portal URL'), self.url_edit)
        form.addRow("API key", self.key_edit)

        note = QLabel(tx("API key disimpan terenkripsi di Auth Manager QGIS.", 'The API key is stored encrypted in the QGIS Auth Manager.'))
        note.setWordWrap(True)
        note.setAlignment(Qt.AlignmentFlag.AlignLeft)
        # Non-blocking: plain HTTP is allowed, but the user is told the key is exposed.
        self.insecure_note = QLabel(INSECURE_URL_WARNING)
        self.insecure_note.setWordWrap(True)
        self.insecure_note.setStyleSheet("color: #b35900;")
        self.insecure_note.setVisible(False)
        self.url_edit.textChanged.connect(lambda text: self.insecure_note.setVisible(is_insecure_url(text)))
        self.insecure_note.setVisible(is_insecure_url(self.url_edit.text()))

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
            QMessageBox.warning(self, "GeoHub", tx("Nama koneksi wajib diisi dan tidak boleh memuat '/' atau '\\'.", "A connection name is required and cannot contain '/' or '\\'."))
            return
        if not base_url.lower().startswith(("http://", "https://")):
            QMessageBox.warning(self, "GeoHub", tx("URL portal harus diawali http:// atau https://.", 'The portal URL must start with http:// or https://.'))
            return
        if not api_key:
            QMessageBox.warning(self, "GeoHub", tx("API key wajib diisi.", 'An API key is required.'))
            return

        try:
            authcfg = create_auth_config(name, api_key)
        except RuntimeError as exc:
            QMessageBox.critical(self, "GeoHub", str(exc))
            return

        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            me = make_client(base_url, authcfg).me() or {}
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
        # Layers added with the old (or a removed) key would fail to load from now on.
        self.rekeyed_layers = rekey_project_layers(connection, previous.authcfg if previous else "")

        self.connection = connection
        user = me.get("user", me)  # /api/me returns the user object itself
        self.display_name = user.get("display_name") or user.get("username") or "?"
        message = tx(f"Terhubung sebagai {self.display_name}", f"Connected as {self.display_name}")
        if self.rekeyed_layers:
            message += tx(f"\n{self.rekeyed_layers} layer di proyek ini kini memakai API key yang baru.", f"\n{self.rekeyed_layers} layers in this project now use the new API key.")
        QMessageBox.information(self, "GeoHub", message)
        self.accept()


def _connect_error(exc: ApiError) -> str:
    if exc.status == 401:
        return tx(f"API key ditolak oleh server: {exc.message}", f"The server rejected the API key: {exc.message}")
    if exc.status == 0:
        return tx(f"Tidak dapat menghubungi portal: {exc.message}", f"Cannot reach the portal: {exc.message}")
    return tx(f"Gagal terhubung ({exc.status}): {exc.message}", f"Failed to connect ({exc.status}): {exc.message}")
