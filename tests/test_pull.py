from geohub_qgis.core.changes import Baseline
from geohub_qgis.core.pull import Incoming, plan_pull


def _base(gid, version):
    return Baseline(gid, version, "hash", {})


def _in(gid, version, deleted=False):
    feature = None if deleted else {"type": "Feature", "properties": {}}
    return Incoming(gid, version, deleted, feature)


def test_unchanged_incoming_update_is_upserted():
    plan = plan_pull([_in("a", 4)], {"a": _base("a", 3)}, set())
    assert [i.id for i in plan.upsert] == ["a"]
    assert plan.delete == []
    assert plan.conflicts == []


def test_unchanged_incoming_tombstone_with_baseline_is_deleted():
    plan = plan_pull([_in("a", 4, deleted=True)], {"a": _base("a", 3)}, set())
    assert plan.delete == ["a"]
    assert plan.upsert == []
    assert plan.conflicts == []


def test_tombstone_for_unknown_id_is_ignored():
    plan = plan_pull([_in("x", 2, deleted=True)], {}, set())
    assert plan.delete == []
    assert plan.upsert == []
    assert plan.conflicts == []


def test_locally_changed_with_different_version_is_conflict():
    incoming = _in("a", 5)
    plan = plan_pull([incoming], {"a": _base("a", 3)}, {"a"})
    assert plan.conflicts == [incoming]
    assert plan.upsert == []
    assert plan.delete == []


def test_locally_deleted_with_different_version_is_conflict():
    incoming = _in("a", 5, deleted=True)
    plan = plan_pull([incoming], {"a": _base("a", 3)}, {"a"})
    assert plan.conflicts == [incoming]
    assert plan.delete == []


def test_locally_changed_with_same_version_is_skipped():
    plan = plan_pull([_in("a", 3)], {"a": _base("a", 3)}, {"a"})
    assert plan.upsert == []
    assert plan.delete == []
    assert plan.conflicts == []


def test_incoming_without_baseline_and_not_local_is_upserted():
    plan = plan_pull([_in("n", 1)], {}, set())
    assert [i.id for i in plan.upsert] == ["n"]
    assert plan.delete == []
    assert plan.conflicts == []
