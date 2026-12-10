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
    assert portal_item_url("https://h/", "a1") == "https://h/workspace?asset=a1"
