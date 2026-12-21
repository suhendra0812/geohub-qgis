import pytest

from geohub_qgis.publish.schema import (
    batch_ops,
    dataset_config,
    field_kind,
    geometry_type_from_wkb,
    json_value,
    safe_field_names,
    to_multi_type,
    upsert_op,
)


@pytest.mark.parametrize(
    ("wkb", "expected"),
    [("Point", "Point"), ("MultiPolygonZ", "MultiPolygon"), ("LineStringZM", "LineString"), ("PolygonM", "Polygon"), ("Point25D", "Point")],
)
def test_geometry_type_from_wkb(wkb, expected):
    assert geometry_type_from_wkb(wkb) == expected


@pytest.mark.parametrize("wkb", ["NoGeometry", "CurvePolygon", "GeometryCollection", "", "Unknown"])
def test_unsupported_geometry_types_are_refused(wkb):
    with pytest.raises(ValueError, match="tidak didukung"):
        geometry_type_from_wkb(wkb)


def test_field_kinds_by_qt_type_id():
    assert [field_kind(i) for i in (1, 2, 4, 6, 10, 14, 16, 15)] == [
        "boolean", "integer", "integer", "decimal", "text", "date", "datetime", "text",
    ]  # fmt: skip
    assert field_kind(12) is None  # QByteArray


def test_safe_field_names_are_valid_and_unique():
    names = safe_field_names(["Nama Jalan", "nama_jalan", "1st", "__id", "a.b", "", "ÅÄ", "x" * 80])
    assert names[:6] == ["Nama_Jalan", "nama_jalan_2", "f_1st", "f_id", "a_b", "kolom"]
    assert len(names[7]) == 63 and len({n.lower() for n in names}) == len(names)
    assert all(n.replace("_", "a").isalnum() and not n[0].isdigit() and not n.startswith("__") for n in names)


def test_dataset_config_maps_datetime_to_date():
    config = dataset_config("Polygon", [("luas", "Luas", "decimal"), ("tgl", "Tanggal", "datetime")])
    assert config["geometry_type"] == "Polygon" and config["crs"] == "EPSG:4326" and config["kind"] == "vector"
    assert [(f["name"], f["dataType"]) for f in config["schema"]] == [("luas", "decimal"), ("tgl", "date")]


def test_json_values():
    assert json_value("decimal", float("nan")) is None
    assert json_value("integer", 3.0) == 3 and json_value("boolean", 1) is True
    assert json_value("text", 12) == "12" and json_value("text", None) is None


def test_geometry_is_promoted_only_to_the_declared_multi_type():
    point = {"type": "Point", "coordinates": [1, 2]}
    assert to_multi_type(point, "Point") is point
    assert to_multi_type(point, "MultiPoint") == {"type": "MultiPoint", "coordinates": [[1, 2]]}
    assert to_multi_type(point, "Polygon") is None and to_multi_type(None, "Point") is None


def test_batches_respect_the_op_and_byte_caps():
    ops = [{"n": i, "pad": "x" * 100} for i in range(10)]
    assert [len(b) for b in batch_ops(iter(ops), max_ops=4)] == [4, 4, 2]
    assert [len(b) for b in batch_ops(ops, max_bytes=250)] == [2] * 5
    assert [len(b) for b in batch_ops([{"pad": "x" * 500}, {"a": 1}], max_bytes=100)] == [1, 1]
    assert list(batch_ops([])) == []


def test_upsert_op_creates_with_a_new_id_and_no_base_version():
    op = upsert_op({"a": 1}, {"type": "Point", "coordinates": [0, 0]})
    assert op["op"] == "upsert" and "base_version" not in op and len(op["id"]) == 36
    assert upsert_op({}, None, "fixed")["id"] == "fixed"
