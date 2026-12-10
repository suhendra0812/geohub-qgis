"""The plugin's ``logging`` output, shown in QGIS's Log Messages panel under the *GeoHub* tab.

Modules log with ``logging.getLogger(__name__)``; every logger under
``geohub_qgis`` reaches the panel once ``install()`` ran (from ``initGui``).
QGIS is imported lazily so the level mapping stays testable without it.
"""

from __future__ import annotations

import logging

TAG = "GeoHub"
LOGGER = logging.getLogger("geohub_qgis")

_handler: logging.Handler | None = None


def message_level_name(levelno: int) -> str:
    """The ``Qgis.MessageLevel`` member for a ``logging`` level."""
    if levelno >= logging.ERROR:
        return "Critical"
    if levelno >= logging.WARNING:
        return "Warning"
    return "Info"


class QgisMessageLogHandler(logging.Handler):
    """Forwards records to ``QgsMessageLog`` (thread-safe, so task threads may log too)."""

    def emit(self, record: logging.LogRecord) -> None:
        from qgis.core import Qgis, QgsMessageLog

        try:
            message = self.format(record)
            level = getattr(Qgis.MessageLevel, message_level_name(record.levelno))
            QgsMessageLog.logMessage(message, TAG, level, notifyUser=False)
        except Exception:  # noqa: BLE001 - logging must never raise into the caller
            self.handleError(record)


def install(level: int = logging.INFO) -> None:
    global _handler
    if _handler is not None:
        return
    _handler = QgisMessageLogHandler()
    _handler.setFormatter(logging.Formatter("%(name)s: %(message)s"))
    LOGGER.addHandler(_handler)
    LOGGER.setLevel(level)
    LOGGER.propagate = False  # keep plugin chatter out of QGIS's Python console


def uninstall() -> None:
    global _handler
    if _handler is not None:
        LOGGER.removeHandler(_handler)
        _handler = None
