from geohub_qgis.core.changes import Baseline, LocalRow, detect_changes, row_hash


def _row(gid, attrs, wkb=b"\x01", geomtype="Point"):
    return LocalRow(gid, wkb, {"type": "Point", "coordinates": [1, 2]}, attrs, geomtype, "Point")


def _base(gid, version, attrs, wkb=b"\x01", readonly=frozenset()):
    clean = {k: v for k, v in attrs.items() if k not in readonly}
    return Baseline(gid, version, row_hash(wkb, clean), clean)


def test_unchanged_row_is_not_a_change():
    attrs = {"nama": "x", "kondisi": "baik"}
    assert detect_changes([_row("a", attrs)], {"a": _base("a", 3, attrs)}, set()) == []


def test_create_update_delete():
    base = {
        "a": _base("a", 3, {"nama": "x", "kondisi": "baik"}),
        "b": _base("b", 1, {"nama": "y"}),
    }
    rows = [_row("a", {"nama": "x", "kondisi": "rusak"}), _row("c", {"nama": "z", "n": None})]
    ch = {c.geohub_id: c for c in detect_changes(rows, base, set())}
    assert ch["a"].kind == "update" and ch["a"].base_version == 3
    assert ch["a"].changed_props == {"kondisi": "rusak"}
    assert ch["c"].kind == "create" and ch["c"].base_version is None
    assert ch["c"].changed_props == {"nama": "z"}
    assert ch["b"].kind == "delete" and ch["b"].base_version == 1 and ch["b"].row is None


def test_readonly_field_edit_is_ignored():
    ro = {"extra"}
    base = {"a": _base("a", 2, {"nama": "x", "extra": "1"}, readonly=ro)}
    assert detect_changes([_row("a", {"nama": "x", "extra": "2"})], base, ro) == []
    out = detect_changes([_row("a", {"nama": "q", "extra": "2"})], base, ro)
    assert len(out) == 1 and out[0].changed_props == {"nama": "q"}


def test_geometry_only_change_is_update_with_no_props():
    base = {"a": _base("a", 2, {"nama": "x"}, wkb=b"\x01")}
    out = detect_changes([_row("a", {"nama": "x"}, wkb=b"\x02")], base, set())
    assert out[0].kind == "update" and out[0].changed_props == {}


def test_baseline_keys_without_a_writable_column_are_never_pushed_as_null():
    ro = {"extra"}
    # A baseline holding a read-only key and a key the clone has no column for.
    base = {"a": Baseline("a", 2, "", {"nama": "x", "extra": "1", "GEOM": "srv"})}
    (change,) = detect_changes([_row("a", {"nama": "y", "extra": "1"})], base, ro)
    assert change.changed_props == {"nama": "y"}
