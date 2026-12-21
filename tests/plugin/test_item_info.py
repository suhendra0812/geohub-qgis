import pytest

from geohub_qgis.item_info import (
    access_label,
    can_add_to_map,
    can_clone,
    changed_fields,
    format_count,
    format_extent,
    parse_tags,
    permission_at_least,
    share_label,
    summary_line,
    title_of,
    type_label,
)

DATASET = {"id": "a1", "type": "dataset", "title": "Jalan", "description": "d", "tags": ["x"], "access": "org"}
TABLE = {**DATASET, "config": {"kind": "table"}}


def test_labels():
    assert title_of({"id": "a1", "title": "  "}) == "a1"
    assert type_label(DATASET) == "Dataset" and type_label(TABLE) == "Tabel" and type_label({"type": "map"}) == "Peta"
    assert type_label({"type": "raster"}) == "Raster" and type_label({"type": "datasource"}) == "Database"
    assert access_label({**DATASET, "shared": True}) == "Organisasi, dibagikan"
    assert summary_line({**DATASET, "owner": "Ani"}) == "Dataset · Ani · Organisasi"


def test_what_can_be_done():
    assert can_add_to_map(DATASET) and not can_add_to_map(TABLE) and not can_add_to_map({"type": "map"})
    assert can_clone(TABLE) and not can_clone({"type": "map"})


@pytest.mark.parametrize(
    ("have", "needed", "ok"),
    [("manage", "edit", True), ("edit", "edit", True), ("view", "edit", False), ("", "view", False)],
)
def test_permission_at_least(have, needed, ok):
    assert permission_at_least({"permission": have}, needed) is ok


def test_tags_are_trimmed_and_deduplicated_case_insensitively():
    assert parse_tags(" jalan, ,Jalan, sungai ,") == ["jalan", "sungai"]


def test_changed_fields_only_reports_differences():
    assert changed_fields(DATASET, " Jalan ", "d\n", ["x"]) == {}
    assert changed_fields(DATASET, "Jalan baru", "d", []) == {"title": "Jalan baru", "tags": []}
    with pytest.raises(ValueError):
        changed_fields(DATASET, "  ", "d", ["x"])


def test_formatting():
    assert format_extent([106.8, -6.2, 107, -6]) == "106.80000, -6.20000, 107.00000, -6.00000"
    assert format_extent(None) == "-" and format_extent(["a", 1, 2, 3]) == "-"
    assert format_count(1234567) == "1.234.567" and format_count(None) == "-"


def test_share_label():
    share = {"principal_type": "team", "principal_name": "GIS", "permission": "edit", "expires_at": "2027-01-02T00:00:00Z"}
    assert share_label(share) == "Tim: GIS (Edit, sampai 2027-01-02)"
