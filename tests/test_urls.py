from geohub_qgis.core.urls import is_insecure_url, normalize_portal_url, same_portal


def test_same_portal_ignores_trailing_slashes_and_spaces():
    assert same_portal("https://gis.example.id/", " https://gis.example.id")
    assert same_portal("https://gis.example.id/geohub//", "https://gis.example.id/geohub")
    assert not same_portal("https://gis.example.id", "https://other.example.id")
    assert not same_portal("http://gis.example.id", "https://gis.example.id")
    assert normalize_portal_url("https://a.id/") == "https://a.id"


def test_insecure_url_only_for_plain_http_off_localhost():
    assert is_insecure_url("http://gis.example.id")
    assert is_insecure_url("HTTP://10.0.0.5:8080/")
    for url in ("https://gis.example.id", "http://localhost:5173", "http://127.0.0.1:18080",
                "http://[::1]:8080", "http://app.localhost", "http://127.1.2.3", "", "gis.example.id"):
        assert not is_insecure_url(url), url
