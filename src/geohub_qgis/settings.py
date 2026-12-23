"""GeoHub connections: name and portal URL in QgsSettings, API key in the Auth Manager.

The API key is only ever handed to the QGIS Auth Manager (encrypted store);
settings hold nothing but the auth config id.
"""

from __future__ import annotations

from dataclasses import dataclass

from qgis.core import QgsApplication, QgsAuthMethodConfig, QgsSettings

from .i18n import tx
from .qgis_compat import store_auth_config

SETTINGS_GROUP = "geohub/connections"
AUTH_METHOD = "APIHeader"


@dataclass(frozen=True)
class Connection:
    name: str
    base_url: str
    authcfg: str


def valid_name(name: str) -> bool:
    return bool(name.strip()) and "/" not in name and "\\" not in name


def load_connections() -> list[Connection]:
    settings = QgsSettings()
    settings.beginGroup(SETTINGS_GROUP)
    try:
        names = sorted(settings.childGroups(), key=str.lower)
        return [
            Connection(name, str(settings.value(f"{name}/base_url", "")), str(settings.value(f"{name}/authcfg", "")))
            for name in names
        ]
    finally:
        settings.endGroup()


def get_connection(name: str) -> Connection | None:
    return next((c for c in load_connections() if c.name == name), None)


def save_connection(c: Connection) -> None:
    if not valid_name(c.name):
        raise ValueError(tx("nama koneksi tidak boleh kosong atau memuat '/' atau '\\'", "the connection name cannot be empty or contain '/' or '\\'"))
    settings = QgsSettings()
    settings.setValue(f"{SETTINGS_GROUP}/{c.name}/base_url", c.base_url.rstrip("/"))
    settings.setValue(f"{SETTINGS_GROUP}/{c.name}/authcfg", c.authcfg)


def remove_connection(name: str, remove_auth: bool = True) -> None:
    existing = get_connection(name)
    QgsSettings().remove(f"{SETTINGS_GROUP}/{name}")
    if remove_auth and existing and existing.authcfg:
        remove_auth_config(existing.authcfg)


def sign_out(name: str) -> Connection | None:
    """Drop the connection's API key from the Auth Manager but keep its name and URL."""
    existing = get_connection(name)
    if existing is None:
        return None
    if existing.authcfg:
        remove_auth_config(existing.authcfg)
    signed_out = Connection(existing.name, existing.base_url, "")
    save_connection(signed_out)
    return signed_out


def create_auth_config(name: str, api_key: str) -> str:
    """Store ``api_key`` as an APIHeader config (``Authorization: Bearer <key>``); return its id."""
    manager = QgsApplication.authManager()
    if manager.isDisabled():
        raise RuntimeError(tx(f"Auth Manager QGIS tidak aktif: {manager.disabledMessage()}", f"The QGIS Auth Manager is disabled: {manager.disabledMessage()}"))
    # Prompts for (or creates) the master password when it is not yet set.
    if not manager.setMasterPassword(True):
        raise RuntimeError(tx("Kata sandi master Auth Manager QGIS diperlukan untuk menyimpan API key.", 'The QGIS Auth Manager master password is needed to store the API key.'))
    config = QgsAuthMethodConfig(AUTH_METHOD)
    config.setName(f"GeoHub - {name}")
    config.setConfig("Authorization", f"Bearer {api_key.strip()}")
    authcfg = store_auth_config(manager, config)
    if not authcfg:
        raise RuntimeError(tx("Gagal menyimpan API key ke Auth Manager QGIS.", 'Could not store the API key in the QGIS Auth Manager.'))
    return authcfg


def remove_auth_config(authcfg: str) -> None:
    manager = QgsApplication.authManager()
    if authcfg in manager.configIds():
        manager.removeAuthenticationConfig(authcfg)
