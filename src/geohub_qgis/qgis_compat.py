"""The only place where QGIS 3.40 / QGIS 4.x API differences are handled."""

from __future__ import annotations

from qgis.core import QgsAuthManager, QgsAuthMethodConfig, QgsVectorLayer


def save_default_style(layer: QgsVectorLayer, name: str) -> str:
    """Save ``layer``'s style as the default style in its data source; return an error ("" = ok).

    QGIS 4 adds ``saveStyleToDatabaseV2`` and deprecates ``saveStyleToDatabase``;
    QGIS 3.40 only has the latter.
    """
    if hasattr(layer, "saveStyleToDatabaseV2"):
        _result, error = layer.saveStyleToDatabaseV2(name, "", True, "")
        return error or ""
    return layer.saveStyleToDatabase(name, "", True, "") or ""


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


def field_type_id(field) -> int:
    """The Qt type id of a ``QgsField`` as an int: ``QVariant.Type`` on Qt 5, ``QMetaType.Type`` on Qt 6."""
    kind = field.type()
    return int(getattr(kind, "value", kind))
