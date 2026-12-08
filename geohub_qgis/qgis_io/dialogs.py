"""Connect dialog (*GeoHub > Hubungkan…*)."""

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

from .client import ApiError, GeoHubClient
from .connection import (
    Connection,
    create_auth_config,
    get_connection,
    remove_auth_config,
    save_connection,
    valid_name,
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

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._connect)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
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
