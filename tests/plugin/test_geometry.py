from geohub_qgis.offline.geometry import dominant_type, family, restore_type, to_multi


def test_restore_type_single_part_multi_back_to_point():
    g = {"type": "MultiPoint", "coordinates": [[1, 2]]}
    assert restore_type(g, "Point") == {"type": "Point", "coordinates": [1, 2]}


def test_restore_type_keeps_multi_with_two_parts():
    g = {"type": "MultiPoint", "coordinates": [[1, 2], [3, 4]]}
    assert restore_type(g, "Point") == g


def test_restore_type_keeps_multi_when_original_was_multi_or_none():
    g = {"type": "MultiPolygon", "coordinates": [[[[0, 0], [1, 0], [1, 1], [0, 0]]]]}
    assert restore_type(g, "MultiPolygon") == g
    assert restore_type(g, None) == g
    assert restore_type(None, "Point") is None


def test_family_and_to_multi():
    assert family("LineString") == "line"
    assert family(None) == "none"
    assert family("GeometryCollection") == "collection"
    poly = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
    assert to_multi(poly)["type"] == "MultiPolygon"
    assert to_multi(poly)["coordinates"] == [poly["coordinates"]]
    assert to_multi(None) is None


def test_dominant_type():
    assert dominant_type(["Point", "MultiPoint", "Point"]) == "Point"
    assert dominant_type(["Point", "MultiPoint"]) == "Point"
    assert dominant_type(["MultiPoint", "MultiPoint", "Point"]) == "MultiPoint"
