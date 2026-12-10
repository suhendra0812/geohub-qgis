from datetime import date, datetime, timezone

from geohub_qgis.offline.layout import (
    SYSTEM_COLUMNS,
    cell_value,
    format_date,
    format_datetime,
    layer_name,
    layer_types,
    parse_datetime,
    readonly_fields,
    safe_file_stem,
    split_by_family,
    usable_specs,
    value_map,
    value_range,
)
from geohub_qgis.offline.schema import FieldSpec, field_specs


def feat(gtype, fid="x"):
    geom = None if gtype is None else {"type": gtype, "coordinates": []}
    return {"type": "Feature", "id": fid, "geometry": geom, "properties": {}}


def test_layer_name_per_family():
    assert layer_name("Jalan ", "line") == "Jalan_garis"
    assert layer_name("Aset", "none") == "Aset_tanpa_geometri"
    assert [layer_name("A", f) for f in ("point", "polygon")] == ["A_titik", "A_area"]


def test_safe_file_stem():
    assert safe_file_stem('Data: "A/B"?') == "Data_ _A_B_"
    assert safe_file_stem("  ...  ") == "geohub"


def test_split_by_family_skips_collections_and_orders():
    feats = [feat("Polygon"), feat("Point"), feat(None), feat("GeometryCollection"), feat("MultiPoint")]
    groups, skipped = split_by_family(feats)
    assert skipped == 1
    assert list(groups) == ["point", "polygon", "none"]
    assert len(groups["point"]) == 2


def test_layer_types_dominant_per_family():
    groups, _ = split_by_family([feat("Point"), feat("MultiPoint"), feat("Point"), feat("Polygon"), feat(None)])
    assert layer_types(groups) == {"point": "Point", "polygon": "Polygon"}


def test_usable_specs_drops_reserved_and_case_duplicates():
    specs = [
        FieldSpec("nama", "text", "nama", False, None, None, False),
        FieldSpec("Nama", "text", "Nama", False, None, None, True),
        FieldSpec("geohub_id", "text", "x", False, None, None, True),
        FieldSpec("FID", "text", "x", False, None, None, True),
        FieldSpec("Geom", "text", "x", False, None, None, True),
    ]
    kept, dropped = usable_specs(specs)
    assert [s.name for s in kept] == ["nama"]
    assert dropped == ["Nama", "geohub_id", "FID", "Geom"]


def test_readonly_fields_include_system_columns():
    specs = field_specs([{"name": "a"}], None, [{"a": 1, "z": 2}])
    assert readonly_fields(specs) == ["z", *SYSTEM_COLUMNS]


def test_cell_value_conversions():
    assert cell_value("text", {"a": 1}) == '{"a": 1}'
    assert cell_value("text", 5) == "5"
    assert cell_value("integer", "12") == 12
    assert cell_value("integer", 2.0) == 2
    assert cell_value("integer", 2.5) is None
    assert cell_value("integer", "abc") is None
    assert cell_value("decimal", "1.5") == 1.5
    assert cell_value("boolean", "ya") is True
    assert cell_value("boolean", 0) is False
    assert cell_value("boolean", "maybe") is None
    assert cell_value("date", "2026-01-02") == date(2026, 1, 2)
    assert cell_value("datetime", "2026-01-02T08:00:00+07:00") == datetime(2026, 1, 2, 1, tzinfo=timezone.utc)
    assert cell_value("date", None) is None


def test_parse_datetime_forms():
    assert parse_datetime("2026-01-02") == datetime(2026, 1, 2)
    assert parse_datetime("2026-01-02T08:00:00Z") == datetime(2026, 1, 2, 8, tzinfo=timezone.utc)
    assert parse_datetime("2026-01-02 08:00:00") == datetime(2026, 1, 2, 8)
    assert parse_datetime("nope") is None


def test_format_datetime_and_date():
    assert format_datetime(2026, 1, 2, 3, 4, 5.0, 100) == "2026-01-02T03:04:05Z"
    assert format_datetime(2026, 1, 2, 3, 4, 5.25, 128) == "2026-01-02T03:04:05.250+07:00"
    assert format_datetime(2026, 1, 2, 3, 4, 5.0, 96) == "2026-01-02T03:04:05-01:00"
    assert format_datetime(2026, 1, 2, 3, 4, 5.0, 0) == "2026-01-02T03:04:05"
    assert format_date(2026, 1, 2) == "2026-01-02"


def test_value_map_and_range():
    coded = {"type": "coded", "values": [{"code": 1, "label": "Baik"}, {"code": "r", "label": ""}]}
    assert value_map(coded) == [("Baik", 1), ("r", "r")]
    assert value_map({"type": "range", "min": 0, "max": 5}) is None
    assert value_range({"type": "range", "min": 0, "max": None}) == (0, None)
    assert value_range(coded) is None
    assert value_map(None) is None
