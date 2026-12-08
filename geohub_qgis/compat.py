"""The only place where QGIS 3.40 / QGIS 4.x API differences are handled."""

from __future__ import annotations

from qgis.core import QgsAuthManager, QgsAuthMethodConfig


def store_auth_config(manager: QgsAuthManager, config: QgsAuthMethodConfig) -> str:
    """Store ``config`` and return its new id ("" on failure).

    Depending on the bindings, ``storeAuthenticationConfig`` returns either a
    bool (config updated in place) or a ``(bool, config)`` tuple.
    """
    result = manager.storeAuthenticationConfig(config)
    if isinstance(result, tuple):
        ok, stored = result[0], result[1]
        return stored.id() if ok and stored is not None else ""
    return config.id() if result else ""
