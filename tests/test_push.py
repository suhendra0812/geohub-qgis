from geohub_qgis.core.changes import Change, LocalRow
from geohub_qgis.core.push import batches, build_ops, classify


def test_build_ops_restores_single_geometry():
    geom = {"type": "MultiPoint", "coordinates": [[1, 2]]}
    row = LocalRow("c", b"x", geom, {"nama": "z"}, "Point", "Point")
    op = build_ops([Change("create", "c", None, row, {"nama": "z"})])[0]
    assert op["op"] == "upsert" and op["id"] == "c"
    assert op["geometry"] == {"type": "Point", "coordinates": [1, 2]}
    assert "base_version" not in op and op["properties"] == {"nama": "z"}


def test_build_ops_update_and_delete():
    geom = {"type": "Point", "coordinates": [1, 2]}
    row = LocalRow("a", b"x", geom, {}, None, "Point")
    ops = build_ops([Change("update", "a", 3, row, {"k": 1}), Change("delete", "b", 1, None, {})])
    assert ops[0]["base_version"] == 3 and ops[0]["geometry"] == geom
    assert ops[1] == {"op": "delete", "id": "b", "base_version": 1}


def test_batches_split_at_1000():
    assert [len(b) for b in batches(list(range(2500)))] == [1000, 1000, 500]
    assert batches([]) == []


def test_classify_partial_results_leaves_rest_pending():
    out = classify(
        [
            {"id": "a", "status": "ok", "version": 4},
            {"id": "b", "status": "conflict", "server": {"id": "b"}},
            {"id": "c", "status": "denied", "message": "x"},
            {"id": "d", "status": "ok"},
        ]
    )
    assert out.accepted == [("a", 4), ("d", None)]
    assert out.conflicts == [("b", {"id": "b"})]
    assert out.rejected == [("c", "denied", "x")]
