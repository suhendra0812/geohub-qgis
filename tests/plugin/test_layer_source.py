import pytest

from geohub_qgis.layer_source import (
    LayerTarget,
    match_layer,
    ogc_layer_uri,
    parse_source,
    portal_item_url,
    with_authcfg,
)

CONNECTIONS = [("kantor", "https://geohub.example/"), ("lokal", "http://localhost:8080")]


def test_uri_round_trips_through_the_parser():
    uri = ogc_layer_uri("https://geohub.example/", "a1", "cfg1")
    assert parse_source(uri) == {"url": "https://geohub.example/ogc", "typename": "a1", "authcfg": "cfg1"}


def test_parser_reads_bare_values_and_escaped_quotes():
    assert parse_source(r"pageSize=10 url='https://h/o\'k/ogc' typename=a1") == {
        "pageSize": "10",
        "url": "https://h/o'k/ogc",
        "typename": "a1",
    }


def test_layer_matches_its_connection_whatever_the_parameter_order():
    source = "typename='a1' authcfg='cfg1' url='https://geohub.example/ogc' restrictToRequestBBOX='1'"
    assert match_layer(source, CONNECTIONS) == LayerTarget("kantor", "a1", "cfg1")


@pytest.mark.parametrize(
    "source",
    [
        "url='https://other.example/ogc' typename='a1'",  # another portal
        "url='https://geohub.example/wfs' typename='a1'",  # not the OGC API endpoint
        "url='https://geohub.example/ogc'",  # no dataset
        "",
    ],
)
def test_other_sources_do_not_match(source):
    assert match_layer(source, CONNECTIONS) is None


def test_authcfg_is_replaced_or_added():
    assert with_authcfg("url='u' authcfg='old' typename='a'", "new") == "url='u' authcfg='new' typename='a'"
    assert with_authcfg("url='u' authcfg=old", "new") == "url='u' authcfg='new'"
    assert with_authcfg("url='u' ", "new") == "url='u' authcfg='new'"


def test_portal_item_url():
    assert portal_item_url("https://h/", "a1") == "https://h/catalogue/item/a1"


# ---------------------------------------------------------------- vector tiles

from geohub_qgis.layer_source import (  # noqa: E402
    LARGE_FEATURE_COUNT,
    is_tile_source,
    parse_tile_source,
    prefer_tiles,
    vector_tile_uri,
)


def test_tile_uri_keeps_the_xyz_placeholders_and_auth():
    uri = vector_tile_uri("https://geohub.example/", "a1", "cfg1")
    assert uri == "type=xyz&url=https://geohub.example/api/tiles/a1/{z}/{x}/{y}.pbf&zmin=0&zmax=14&authcfg=cfg1"
    assert "authcfg" not in vector_tile_uri("https://h", "a1", "")
    assert is_tile_source(uri) and not is_tile_source(ogc_layer_uri("https://h", "a1", "c"))


def test_tile_layers_match_their_connection_and_dataset():
    uri = vector_tile_uri("https://geohub.example", "a1", "cfg1")
    assert match_layer(uri, CONNECTIONS) == LayerTarget("kantor", "a1", "cfg1")
    # QGIS may percent-encode the placeholders when it saves the project
    saved = uri.replace("{", "%7B").replace("}", "%7D")
    assert parse_tile_source(saved)["url"].endswith("/{z}/{x}/{y}.pbf")
    assert match_layer(saved, CONNECTIONS) == LayerTarget("kantor", "a1", "cfg1")
    assert match_layer(vector_tile_uri("https://other.example", "a1", "c"), CONNECTIONS) is None
    assert match_layer("type=xyz&url=https://geohub.example/tiles/{z}/{x}/{y}.pbf", CONNECTIONS) is None


def test_tile_authcfg_is_replaced_without_touching_the_other_parameters():
    uri = vector_tile_uri("https://h", "a1", "old")
    assert with_authcfg(uri, "new") == vector_tile_uri("https://h", "a1", "new")
    assert with_authcfg(vector_tile_uri("https://h", "a1", ""), "new") == vector_tile_uri("https://h", "a1", "new")
    mid = uri.replace("&authcfg=old", "&authcfg=old&zmax=14")
    assert with_authcfg(mid, "new").endswith("&authcfg=new&zmax=14")


def test_large_datasets_prefer_tiles():
    assert prefer_tiles({"feature_count": LARGE_FEATURE_COUNT})
    assert not prefer_tiles({"feature_count": LARGE_FEATURE_COUNT - 1})
    assert not prefer_tiles({"feature_count": None}) and not prefer_tiles({})
