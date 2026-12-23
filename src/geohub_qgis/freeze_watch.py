"""Opt-in watchdog that records what the GUI thread was doing when QGIS froze.

A frozen QGIS shows nothing: no error, no traceback, and the Log Messages
panel cannot repaint. This watch makes the next freeze leave evidence. A
QTimer on the GUI thread beats a heartbeat; a daemon thread notices when the
heartbeat goes stale and writes the GUI thread's Python stack to
``<QGIS profile>/geohub_freeze.log`` (a file, because the process may be
killed before the GUI recovers) and to the *GeoHub* log tab.

Off by default. Turn it on with the environment variable
``GEOHUB_FREEZE_WATCH=1`` or the setting ``geohub/debug/freeze_watch=true``,
then restart QGIS. See docs/development.md.

The stall logic (``Heartbeat``) is pure and tested; QGIS is imported lazily.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .i18n import tx

LOGGER = logging.getLogger(__name__)
ENV_VAR = "GEOHUB_FREEZE_WATCH"
SETTING = "geohub/debug/freeze_watch"
BEAT_MS = 250
STALL_SECONDS = 3.0
LOG_NAME = "geohub_freeze.log"


class Heartbeat:
    """Decides, from beat times alone, when a stall starts and ends.

    ``check(now)`` returns ``("stall", age)`` once when the last beat is older
    than ``threshold``, then ``("recovered", duration)`` once the beats resume;
    otherwise None.
    """

    def __init__(self, threshold: float, now: float) -> None:
        self.threshold = threshold
        self.last_beat = now
        self.stalled_since: float | None = None

    def beat(self, now: float) -> None:
        self.last_beat = now

    def check(self, now: float) -> tuple[str, float] | None:
        age = now - self.last_beat
        if self.stalled_since is None:
            if age > self.threshold:
                self.stalled_since = self.last_beat
                return ("stall", age)
            return None
        if age <= self.threshold:
            duration = self.last_beat - self.stalled_since
            self.stalled_since = None
            return ("recovered", duration)
        return None


def enabled(env: dict[str, str] | None = None, setting: Any = None) -> bool:
    value = (env if env is not None else os.environ).get(ENV_VAR, "")
    if value.strip().lower() in ("1", "true", "yes", "on"):
        return True
    return str(setting).strip().lower() in ("1", "true", "yes", "on") if setting is not None else False


def thread_stack(thread_id: int) -> str:
    frame = sys._current_frames().get(thread_id)  # noqa: SLF001 - the documented way to read another thread's stack
    return "".join(traceback.format_stack(frame)) if frame is not None else tx("(stack tidak tersedia)", "(stack unavailable)") + "\n"


class FreezeWatch:
    def __init__(self, log_path: Path, gui_thread_id: int, clock: Callable[[], float] = time.monotonic):
        self.log_path = log_path
        self.gui_thread_id = gui_thread_id
        self.clock = clock
        self.heartbeat = Heartbeat(STALL_SECONDS, clock())
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._watch, name="geohub-freeze-watch", daemon=True)
        self._timer: Any = None

    def start(self) -> None:
        from qgis.PyQt.QtCore import QTimer

        self._timer = QTimer()
        self._timer.setInterval(BEAT_MS)
        self._timer.timeout.connect(lambda: self.heartbeat.beat(self.clock()))
        self._timer.start()
        self._thread.start()
        LOGGER.info(tx("freeze watch aktif; laporan ditulis ke %s", "freeze watch on; reports go to %s"), self.log_path)

    def stop(self) -> None:
        self._stop.set()
        if self._timer is not None:
            self._timer.stop()
            self._timer = None

    def _watch(self) -> None:
        while not self._stop.wait(BEAT_MS / 1000):
            event = self.heartbeat.check(self.clock())
            if event is None:
                continue
            kind, seconds = event
            if kind == "stall":
                self._write(tx("GUI thread tidak merespons", "GUI thread not responding for") + f" {seconds:.1f} s. Stack:\n{thread_stack(self.gui_thread_id)}")
            else:
                self._write(tx("GUI thread pulih setelah", "GUI thread recovered after") + f" {seconds:.1f} s.\n")

    def _write(self, text: str) -> None:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(f"[{stamp}] {text}\n")
        except OSError:
            pass
        LOGGER.warning(text.rstrip())


_watch: FreezeWatch | None = None


def start_if_enabled() -> FreezeWatch | None:
    """Start the watch when enabled (call on the GUI thread, from ``initGui``)."""
    global _watch
    from qgis.core import QgsApplication, QgsSettings

    if _watch is not None or not enabled(setting=QgsSettings().value(SETTING, None)):
        return _watch
    _watch = FreezeWatch(Path(QgsApplication.qgisSettingsDirPath()) / LOG_NAME, threading.get_ident())
    _watch.start()
    return _watch


def stop() -> None:
    global _watch
    if _watch is not None:
        _watch.stop()
        _watch = None
