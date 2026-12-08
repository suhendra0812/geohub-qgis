from geohub_qgis.core.schema import date_kind, field_specs


def test_date_kind_detects_time():
    assert date_kind(["2026-01-02", None]) == "date"
    assert date_kind(["2026-01-02", "2026-01-02T08:00:00+07:00"]) == "datetime"


SCHEMA = [
    {"name": "nama", "alias": "Nama", "dataType": "text", "required": True},
    {"name": "rahasia", "dataType": "text"},
    {"name": "tgl", "dataType": "date"},
]


def test_field_specs_filters_and_marks_unregistered():
    specs = field_specs(
        SCHEMA, ["nama", "tgl", "extra"], [{"nama": "A", "tgl": "2026-01-02", "extra": 1}]
    )
    assert [s.name for s in specs] == ["nama", "tgl", "extra"]
    assert specs[0].required and specs[0].alias == "Nama"
    assert specs[1].kind == "date"
    assert specs[2].kind == "text" and specs[2].readonly


def test_field_specs_readable_none_means_all():
    specs = field_specs(SCHEMA, None, [{"nama": "A", "zeta": 1, "extra": 2}])
    assert [s.name for s in specs] == ["nama", "rahasia", "tgl", "extra", "zeta"]
    assert specs[1].alias == "rahasia" and not specs[1].readonly


def test_field_specs_datetime_from_values():
    specs = field_specs(
        [{"name": "tgl", "dataType": "date"}], None, [{"tgl": "2026-01-02T08:00:00Z"}]
    )
    assert specs[0].kind == "datetime"
