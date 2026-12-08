from geohub_qgis.core.changes import Baseline, Change, LocalRow, detect_changes
from geohub_qgis.core.conflicts import keep_mine_baseline, server_record, server_version
from geohub_qgis.core.pull import Incoming
from geohub_qgis.core.push import change_counts


def test_server_record_from_pull_change():
    feat = {"type": "Feature", "id": "a", "geometry": {"type": "Point", "coordinates": [1, 2]}, "properties": {"n": 1}}
    rec = server_record(Incoming("a", 7, False, feat))
    assert rec == {"type": "Feature", "id": "a", "version": 7, "deleted": False,
                   "geometry": feat["geometry"], "properties": {"n": 1}}
    gone = server_record(Incoming("b", 9, True, None))
    assert gone["deleted"] and gone["geometry"] is None and gone["properties"] == {} and server_version(gone) == 9


def test_keep_mine_rebases_on_server_copy_without_readonly_fields():
    server = {"version": 5, "deleted": False, "properties": {"n": 1, "m": "srv", "extra": "ro"}}
    assert keep_mine_baseline("a", server, {"extra"}, ["n", "m", "extra"]) == Baseline("a", 5, "", {"n": 1, "m": "srv"})


def test_keep_mine_leaves_server_only_properties_alone():
    # GEOM was dropped as a reserved name at clone time; "baru" was added on the server later.
    server = {"version": 5, "properties": {"n": 1, "m": "srv", "GEOM": "x", "baru": "lain"}}
    base = keep_mine_baseline("a", server, set(), ["n", "m"])
    assert base == Baseline("a", 5, "", {"n": 1, "m": "srv"})
    row = LocalRow("a", b"g", None, {"n": 2, "m": "srv"}, None, "Point")
    (change,) = detect_changes([row], {"a": base}, set())
    assert change.changed_props == {"n": 2}


def test_keep_mine_pushes_every_differing_attribute():
    base = keep_mine_baseline("a", {"version": 5, "properties": {"n": 1, "m": "srv"}}, set(), ["n", "m"])
    row = LocalRow("a", b"g", None, {"n": 1, "m": "mine"}, None, "Point")
    (change,) = detect_changes([row], {"a": base}, set())
    assert change.kind == "update" and change.base_version == 5 and change.changed_props == {"m": "mine"}
    same = LocalRow("a", b"g", None, {"n": 1, "m": "srv"}, None, "Point")
    assert [c.kind for c in detect_changes([same], {"a": base}, set())] == ["update"]


def test_keep_mine_on_server_delete_drops_baseline():
    assert keep_mine_baseline("a", {"version": 5, "deleted": True}, set(), ["n"]) is None


def test_change_counts():
    changes = [Change("create", "a", None, None, {}), Change("delete", "b", 1, None, {}),
               Change("delete", "c", 1, None, {})]
    assert change_counts(changes) == {"create": 1, "update": 0, "delete": 2}
