import math

from geohub_qgis.maps.model import (
    MapLayer,
    basemap_id_for_source,
    basemap_xyz,
    build_config,
    extent_for_view,
    layer_entry,
    parse_map,
    view_for_extent,
    wms_source,
    xyz_source,
)

HOSTED = {"id": "l1", "name": "Jalan", "assetId": "a1", "itemType": "vector", "geometryType": "MultiLineString",
          "opacity": 0.5, "style": {"strokeColor": "#ff0000"}, "filter": {"enabled": True, "conditions": []}}  # fmt: skip


def test_layers_are_classified_by_their_source():
    config = {
        "title": "Peta",
        "basemapId": "osm-standard",
        "center": [107.1, -6.3],
        "zoom": 10,
        "layers": [
            HOSTED,
            {"id": "l2", "name": "Titik", "data": {"type": "FeatureCollection", "features": []}},
            {"id": "l3", "name": "Basemap", "ogc": {"serviceType": "WMS", "url": "https://w/wms", "layerName": "x"}},
            {"id": "l4", "name": "Citra", "itemType": "raster", "url": "/api/rasters/r1"},
            {"id": "l5", "name": "Kosong"},
            {"name": "no id"},
        ],
    }
    spec = parse_map(config)
    assert [(layer.id, layer.kind) for layer in spec.layers] == [
        ("l1", "dataset"), ("l2", "geojson"), ("l3", "wms"), ("l4", "unsupported"), ("l5", "unsupported"),
    ]  # fmt: skip
    first = spec.layers[0]
    assert (first.asset_id, first.opacity, first.geometry_type) == ("a1", 0.5, "LineString")
    assert first.style["strokeColor"] == "#ff0000" and first.style["fillColor"]  # defaults fill the gaps
    assert "filter" in first.note and "raster" in spec.layers[3].note
    assert spec.center == (107.1, -6.3) and spec.basemap_id == "osm-standard"


def test_an_empty_or_old_config_still_parses():
    spec = parse_map({}, fallback_title="Lama")
    assert (spec.title, spec.layers, spec.basemap_id) == ("Lama", [], "ofm-liberty")


def test_unknown_renderers_are_dropped_and_known_ones_kept():
    spec = parse_map({"layers": [{"id": "a", "assetId": "x", "renderer": {"type": "heatmap"}},
                                 {"id": "b", "assetId": "y", "renderer": {"type": "unique", "field": "k"}}]})  # fmt: skip
    assert spec.layers[0].renderer is None and spec.layers[1].renderer["field"] == "k"


def test_vector_basemaps_fall_back_to_osm():
    assert basemap_xyz("esri-satellite")[2] == ""
    name, url, note = basemap_xyz("ofm-dark")
    assert name == "OpenStreetMap" and "openstreetmap" in url and "ofm-dark" in note


def test_extent_and_view_are_inverses():
    center, zoom = (107.1, -6.3), 11.5
    extent = extent_for_view(center, zoom, 1000, 600)
    (lon, lat), z = view_for_extent(extent, 1000)
    assert math.isclose(lon, center[0], abs_tol=1e-6) and math.isclose(lat, center[1], abs_tol=1e-6)
    assert math.isclose(z, zoom, abs_tol=1e-6)
    xmin, ymin, xmax, ymax = extent
    assert math.isclose((xmax - xmin) / (ymax - ymin), 1000 / 600)


def test_zoom_zero_shows_the_world_in_one_tile():
    xmin, _, xmax, _ = extent_for_view((0, 0), 0, 512, 512)
    assert math.isclose(xmax - xmin, 40075016.685, rel_tol=1e-6)


def test_service_sources():
    assert xyz_source({"serviceType": "XYZ", "url": "https://t/{z}/{x}/{y}.png"}) == (
        "type=xyz&url=https://t/{z}/{x}/{y}.png&zmax=19&zmin=0"
    )
    assert "{-y}" in xyz_source({"serviceType": "TMS", "tiles": ["https://t/{z}/{x}/{y}.png"], "maxZoom": 12})
    wms = wms_source({"url": "https://w/wms?map=a", "layerName": "Jalan Raya", "format": "image/jpeg"})
    assert "layers=Jalan%20Raya" in wms and "format=image/jpeg" in wms and "url=https://w/wms?map=a" in wms


def test_a_saved_map_references_hosted_layers_and_embeds_the_rest():
    hosted = MapLayer("h", "Jalan", "dataset", asset_id="a1", geometry_type="LineString", opacity=0.7)
    inline = MapLayer("g", "Titik", "geojson", geometry_type="Point", data={"type": "FeatureCollection", "features": []})
    config = build_config("Peta", "ket", "esri-satellite", (107.0, -6.0), 9.123456, [inline, hosted])
    assert config["basemapId"] == "esri-satellite" and config["zoom"] == 9.12
    assert [layer["id"] for layer in config["layers"]] == ["h", "g"]  # top first
    ref, embedded = config["layers"]
    assert ref["assetId"] == "a1" and ref["tileUrl"] == "/api/tiles/a1/{z}/{x}/{y}.pbf" and "data" not in ref
    assert ref["sourceLayer"] == "features" and ref["isUserDataset"] is True
    assert embedded["sourceType"] == "geojson" and embedded["data"]["type"] == "FeatureCollection"
    assert layer_entry(hosted)["opacity"] == 0.7
    # a saved map reads back as the same layers
    again = parse_map(config)
    assert [(layer.id, layer.kind) for layer in again.layers] == [("h", "dataset"), ("g", "geojson")]


def test_basemap_is_recognised_from_a_layer_source():
    assert basemap_id_for_source("type=xyz&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png") == "osm-standard"
    assert basemap_id_for_source("type=xyz&url=https://other/{z}/{x}/{y}.png") is None


def test_label_templates_become_expressions():
    from geohub_qgis.maps.model import label_expression

    assert label_expression("{nama}") == "coalesce(to_string(\"nama\"), '')"
    assert label_expression("{a} - {b}") == "coalesce(to_string(\"a\"), '') || ' - ' || coalesce(to_string(\"b\"), '')"
    assert "char(10)" in label_expression("{a}\n{b} L")
    assert label_expression("it's") == "'it''s'" and label_expression("") == "''"
