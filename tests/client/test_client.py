import json

import pytest

from geohub_client import PAGE_SIZE, ApiError, GeoHubClient, Response


class StubTransport:
    """Records requests and answers from a queue of ``Response``s."""

    def __init__(self, *responses: Response) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, bytes | None]] = []

    def request(self, method: str, url: str, body: bytes | None = None) -> Response:
        self.calls.append((method, url, body))
        return self.responses.pop(0)


def ok(data) -> Response:
    return Response(200, json.dumps(data).encode("utf-8"))


def test_get_builds_url_and_decodes_json():
    transport = StubTransport(ok({"id": "u1"}))
    client = GeoHubClient("https://geohub.example/", transport)
    assert client.me() == {"id": "u1"}
    assert transport.calls == [("GET", "https://geohub.example/api/me", None)]


def test_asset_ids_are_quoted():
    transport = StubTransport(ok({"id": "a/b"}))
    GeoHubClient("https://h", transport).asset("a/b")
    assert transport.calls[0][1] == "https://h/api/assets/a%2Fb"


def test_assets_pages_until_a_short_page():
    full = [{"id": str(i)} for i in range(PAGE_SIZE)]
    transport = StubTransport(ok(full), ok([{"id": "last"}]))
    items = GeoHubClient("https://h", transport).assets(shared_with_me=True, folder=None)
    assert len(items) == PAGE_SIZE + 1
    first, second = (url for _, url, _ in transport.calls)
    assert "shared_with_me=true" in first and "folder" not in first
    assert "type=dataset" in first and "offset=0" in first
    assert f"offset={PAGE_SIZE}" in second


def test_push_posts_json_ops():
    transport = StubTransport(ok({"results": []}))
    GeoHubClient("https://h", transport).push("a1", [{"op": "delete", "id": "x"}])
    method, url, body = transport.calls[0]
    assert (method, url) == ("POST", "https://h/api/assets/a1/sync")
    assert json.loads(body) == {"ops": [{"op": "delete", "id": "x"}]}


def test_pull_passes_cursor_and_limit():
    transport = StubTransport(ok({"changes": []}))
    GeoHubClient("https://h", transport).pull("a1", since=7, limit=10)
    assert transport.calls[0][1] == "https://h/api/assets/a1/sync?since=7&limit=10"


@pytest.mark.parametrize(
    ("response", "status", "message"),
    [
        (Response(403, b'{"error": {"message": "dilarang"}}', "Forbidden"), 403, "dilarang"),
        (Response(500, b"oops", "Server error"), 500, "Server error"),
        (Response(502, b""), 502, "HTTP 502"),
        (Response(0, b"", "Connection refused"), 0, "Connection refused"),
    ],
)
def test_errors_prefer_the_server_message(response, status, message):
    with pytest.raises(ApiError) as info:
        GeoHubClient("https://h", StubTransport(response)).me()
    assert (info.value.status, info.value.message) == (status, message)


def test_invalid_json_is_an_api_error():
    with pytest.raises(ApiError, match="bukan JSON"):
        GeoHubClient("https://h", StubTransport(Response(200, b"<html>"))).me()


def test_empty_body_is_none():
    assert GeoHubClient("https://h", StubTransport(Response(204))).me() is None
