from geohub_qgis.edit.changes import Baseline, Change, LocalRow, detect_changes
from geohub_qgis.edit.conflicts import keep_mine_baseline, server_record, server_version
from geohub_qgis.edit.pull import Incoming
from geohub_qgis.edit.push import change_counts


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


def test_keep_mine_leaves_unstorable_server_values_alone():
    # "n" is an integer column: the server's text could not be stored, so the local cell is empty.
    server = {"version": 5, "properties": {"n": "banyak", "m": "srv", "k": None}}
    kinds = {"n": "integer", "m": "text", "k": "integer"}
    local = {"n": None, "m": "mine", "k": None}
    base = keep_mine_baseline("a", server, set(), ["n", "m", "k"], local=local, kinds=kinds)
    assert base == Baseline("a", 5, "", {"m": "srv", "k": None})
    row = LocalRow("a", b"g", None, local, None, "Point")
    (change,) = detect_changes([row], {"a": base}, set())
    assert change.changed_props == {"m": "mine"}, "the empty integer cell must not wipe the server text"


def test_keep_mine_still_clears_a_storable_value_the_user_emptied():
    server = {"version": 5, "properties": {"n": "7"}}
    base = keep_mine_baseline("a", server, set(), ["n"], local={"n": None}, kinds={"n": "integer"})
    assert base.props == {"n": "7"}
    (change,) = detect_changes([LocalRow("a", b"g", None, {"n": None}, None, "Point")], {"a": base}, set())
    assert change.changed_props == {"n": None}
