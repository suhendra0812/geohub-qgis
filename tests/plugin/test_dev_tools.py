import logging
from pathlib import Path

from geohub_qgis.freeze_watch import FreezeWatch, Heartbeat, enabled
from geohub_qgis.log import QgisMessageLogHandler, message_level_name


def test_heartbeat_reports_a_stall_once_then_the_recovery():
    beat = Heartbeat(threshold=3.0, now=0.0)
    assert beat.check(2.0) is None
    assert beat.check(3.5) == ("stall", 3.5)
    assert beat.check(10.0) is None  # still stalled: reported once
    beat.beat(10.0)
    assert beat.check(10.1) == ("recovered", 10.0)
    assert beat.check(10.2) is None


def test_enabled_by_env_or_setting():
    assert enabled({"GEOHUB_FREEZE_WATCH": "1"})
    assert not enabled({"GEOHUB_FREEZE_WATCH": "0"})
    assert enabled({}, setting="true")
    assert not enabled({}, setting=None)


def test_watch_writes_its_report_to_the_log_file(tmp_path: Path):
    watch = FreezeWatch(tmp_path / "freeze.log", gui_thread_id=0, clock=lambda: 0.0)
    watch._write("GUI thread tidak merespons")
    assert "tidak merespons" in (tmp_path / "freeze.log").read_text(encoding="utf-8")


def test_log_levels_map_to_qgis_message_levels():
    assert message_level_name(logging.DEBUG) == "Info"
    assert message_level_name(logging.WARNING) == "Warning"
    assert message_level_name(logging.CRITICAL) == "Critical"
    assert issubclass(QgisMessageLogHandler, logging.Handler)
