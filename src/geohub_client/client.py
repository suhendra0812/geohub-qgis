"""Blocking JSON client for the GeoHub REST API.

Stdlib only and free of QGIS imports: the network goes through a
``Transport`` (see ``transport.py``). With the QGIS transport, pull and push
must be called from a ``QgsTask``, never on the UI thread.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote, urlencode

from geohub_client.errors import ApiError, error_message
from geohub_client.transport import Transport

PAGE_SIZE = 200  # server maximum for GET /api/assets


class GeoHubClient:
    def __init__(self, base_url: str, transport: Transport) -> None:
        self.base_url = base_url.rstrip("/")
        self.transport = transport

    # ------------------------------------------------------------ endpoints

    def me(self) -> dict[str, Any]:
        return self._request("GET", "/api/me")  # type: ignore[no-any-return]

    def assets(self, **filters: Any) -> list[dict[str, Any]]:
        """All datasets matching ``filters`` (query params of GET /api/assets), all pages."""
        params: dict[str, str] = {}
        for key, value in filters.items():
            if value is None:
                continue
            params[key] = ("true" if value else "false") if isinstance(value, bool) else str(value)
        params["type"] = "dataset"
        params["limit"] = str(PAGE_SIZE)
        items: list[dict[str, Any]] = []
        offset = 0
        while True:
            params["offset"] = str(offset)
            page = self._request("GET", "/api/assets", params)
            items.extend(page)
            if len(page) < PAGE_SIZE:
                return items
            offset += PAGE_SIZE

    def folders(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/folders").get("folders", [])  # type: ignore[no-any-return]

    def asset(self, asset_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/assets/{quote(asset_id, safe='')}")  # type: ignore[no-any-return]

    def pull(self, asset_id: str, since: int, limit: int = 5000) -> dict[str, Any]:
        return self._request(  # type: ignore[no-any-return]
            "GET", f"/api/assets/{quote(asset_id, safe='')}/sync", {"since": str(since), "limit": str(limit)}
        )

    def push(self, asset_id: str, ops: list[dict[str, Any]]) -> dict[str, Any]:
        return self._request(  # type: ignore[no-any-return]
            "POST", f"/api/assets/{quote(asset_id, safe='')}/sync", body={"ops": ops}
        )

    # ------------------------------------------------------------ transport

    def _request(self, method: str, path: str, query: dict[str, str] | None = None, body: Any = None) -> Any:
        if method not in ("GET", "POST"):
            raise ValueError(f"unsupported method {method}")
        url = self.base_url + path
        if query:
            url += "?" + urlencode(query)
        payload = json.dumps(body).encode("utf-8") if method == "POST" else None
        response = self.transport.request(method, url, payload)
        status, content = response.status, response.content
        if not 200 <= status < 300:
            message = error_message(content) or response.error or f"HTTP {status}"
            raise ApiError(status, message)
        try:
            return json.loads(content.decode("utf-8")) if content else None
        except (UnicodeDecodeError, ValueError) as exc:
            raise ApiError(status, f"respons bukan JSON yang valid: {exc}") from exc
