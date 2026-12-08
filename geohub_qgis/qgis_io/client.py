"""Blocking JSON client for the GeoHub REST API.

Requests go through ``QgsBlockingNetworkRequest`` so QGIS proxy and SSL
settings apply and the API key is added by the Auth Manager (``authcfg``);
the key itself never passes through this module. Pull and push must be
called from a ``QgsTask``, never on the UI thread.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote, urlencode

from qgis.core import QgsBlockingNetworkRequest
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

PAGE_SIZE = 200  # server maximum for GET /api/assets


class ApiError(Exception):
    """A failed API call. ``status`` is the HTTP status, 0 for network errors."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"{status}: {message}" if status else message)
        self.status = status
        self.message = message


def _error_message(body: bytes) -> str:
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return ""
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        return str(data["error"].get("message") or "")
    return ""


class GeoHubClient:
    def __init__(self, base_url: str, authcfg: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.authcfg = authcfg

    # ------------------------------------------------------------ endpoints

    def me(self) -> dict:
        return self._request("GET", "/api/me")

    def assets(self, **filters) -> list[dict]:
        """All datasets matching ``filters`` (query params of GET /api/assets), all pages."""
        params: dict[str, str] = {}
        for key, value in filters.items():
            if value is None:
                continue
            params[key] = ("true" if value else "false") if isinstance(value, bool) else str(value)
        params["type"] = "dataset"
        params["limit"] = str(PAGE_SIZE)
        items: list[dict] = []
        offset = 0
        while True:
            params["offset"] = str(offset)
            page = self._request("GET", "/api/assets", params)
            items.extend(page)
            if len(page) < PAGE_SIZE:
                return items
            offset += PAGE_SIZE

    def folders(self) -> list[dict]:
        return self._request("GET", "/api/folders").get("folders", [])

    def asset(self, asset_id: str) -> dict:
        return self._request("GET", f"/api/assets/{quote(asset_id, safe='')}")

    def pull(self, asset_id: str, since: int, limit: int = 5000) -> dict:
        return self._request(
            "GET", f"/api/assets/{quote(asset_id, safe='')}/sync", {"since": str(since), "limit": str(limit)}
        )

    def push(self, asset_id: str, ops: list[dict]) -> dict:
        return self._request("POST", f"/api/assets/{quote(asset_id, safe='')}/sync", body={"ops": ops})

    # ------------------------------------------------------------ transport

    def _request(self, method: str, path: str, query: dict[str, str] | None = None, body: Any = None) -> Any:
        url = self.base_url + path
        if query:
            url += "?" + urlencode(query)
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"Accept", b"application/json")
        blocking = QgsBlockingNetworkRequest()
        blocking.setAuthCfg(self.authcfg)
        if method == "GET":
            blocking.get(request, True)
        elif method == "POST":
            request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
            blocking.post(request, json.dumps(body).encode("utf-8"), True)
        else:
            raise ValueError(f"unsupported method {method}")

        reply = blocking.reply()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        status = int(status) if status is not None else 0
        content = bytes(reply.content())
        if not 200 <= status < 300:
            message = _error_message(content) or blocking.errorMessage() or f"HTTP {status}"
            raise ApiError(status, message)
        try:
            return json.loads(content.decode("utf-8")) if content else None
        except (UnicodeDecodeError, ValueError) as exc:
            raise ApiError(status, f"respons bukan JSON yang valid: {exc}") from exc
