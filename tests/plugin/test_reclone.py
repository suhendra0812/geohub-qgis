from geohub_qgis.edit.changes import Baseline, LocalRow, detect_changes, row_hash
from geohub_qgis.offline.reclone import geometry_changed, plan_carry_over

PT = {"type": "MultiPoint", "coordinates": [[1, 2]]}
PT2 = {"type": "MultiPoint", "coordinates": [[3, 4]]}


def row(gid, wkb, attrs, geometry=PT, geomtype="Point"):
    return LocalRow(gid, wkb, geometry, attrs, geomtype, "Point")


def base(gid, version, wkb, props):
    return Baseline(gid, version, row_hash(wkb, props), props)


def test_geometry_changed_ignores_attribute_edits():
    b = base("a", 1, b"g1", {"n": "x"})
    assert not geometry_changed(row("a", b"g1", {"n": "y"}), b)
    assert geometry_changed(row("a", b"g2", {"n": "x"}), b)


def test_update_overlays_changed_props_on_fresh_row_and_keeps_old_version():
    old = {"a": base("a", 3, b"g1", {"n": "x", "m": 1})}
    local = [row("a", b"g1", {"n": "mine", "m": 1})]
    changes = detect_changes(local, old, set())
    fresh_rows = {"a": row("a", b"g9", {"n": "x", "m": 2}, geometry=PT2)}
    fresh_base = {"a": base("a", 5, b"g9", {"n": "x", "m": 2})}
    plan = plan_carry_over(changes, old, fresh_rows, fresh_base)
    assert plan.upserts == [{"id": "a", "geometry": {"type": "Point", "coordinates": [3, 4]},
                             "properties": {"n": "mine", "m": 2}}]
    assert plan.versions == {"a": 3}
    assert plan.baselines["a"] == Baseline("a", 3, fresh_base["a"].hash, fresh_base["a"].props)
    assert plan.deletes == []


def test_update_with_changed_geometry_takes_local_geometry():
    old = {"a": base("a", 3, b"g1", {"n": "x"})}
    changes = detect_changes([row("a", b"g2", {"n": "x"}, geometry=PT2)], old, set())
    fresh_rows = {"a": row("a", b"g1", {"n": "x"})}
    plan = plan_carry_over(changes, old, fresh_rows, {"a": base("a", 3, b"g1", {"n": "x"})})
    assert plan.upserts[0]["geometry"] == {"type": "Point", "coordinates": [3, 4]}


def test_update_of_row_gone_from_server_keeps_old_baseline():
    old = {"a": base("a", 3, b"g1", {"n": "x"})}
    local = row("a", b"g1", {"n": "y"})
    plan = plan_carry_over(detect_changes([local], old, set()), old, {}, {})
    assert plan.upserts == [{"id": "a", "geometry": {"type": "Point", "coordinates": [1, 2]}, "properties": {"n": "y"}}]
    assert plan.baselines == {"a": old["a"]} and plan.versions == {"a": 3}


def test_create_is_written_whole_without_baseline():
    local = row("n", b"g", {"n": "baru", "ro": "t"}, geomtype=None)
    plan = plan_carry_over(detect_changes([local], {}, set()), {}, {}, {})
    assert plan.upserts == [{"id": "n", "geometry": {"type": "Point", "coordinates": [1, 2]},
                             "properties": {"n": "baru", "ro": "t"}}]
    assert plan.baselines == {} and plan.versions == {"n": None}


def test_delete_removes_fresh_row_and_rebases_on_old_version():
    old = {"d": base("d", 2, b"g", {"n": "x"}), "e": base("e", 1, b"g", {})}
    fresh_base = {"d": base("d", 4, b"g", {"n": "z"})}
    plan = plan_carry_over(detect_changes([], old, set()), old, {"d": row("d", b"g", {"n": "z"})}, fresh_base)
    assert plan.deletes == ["d"]  # "e" is gone on the server too: nothing to do
    assert plan.baselines == {"d": Baseline("d", 2, fresh_base["d"].hash, {"n": "z"})}
    assert plan.upserts == []
