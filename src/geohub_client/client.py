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
METHODS = ("GET", "POST", "PUT", "DELETE")


class GeoHubClient:
    def __init__(self, base_url: str, transport: Transport) -> None:
        self.base_url = base_url.rstrip("/")
        self.transport = transport

    # ------------------------------------------------------------ endpoints

    def me(self) -> dict[str, Any]:
        return self._request("GET", "/api/me")  # type: ignore[no-any-return]

    def assets(self, asset_type: str | None = "dataset", **filters: Any) -> list[dict[str, Any]]:
        """All assets of ``asset_type`` (None: every type) matching ``filters``, all pages.

        ``filters`` are query params of GET /api/assets (``folder``, ``favorites``, ...).
        """
        params = _query(type=asset_type, **filters)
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

    def search(self, text: str, asset_type: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """One page of assets matching ``text`` (title, description and tags), best match first."""
        params = _query(q=text.strip() or None, type=asset_type, limit=max(1, min(limit, PAGE_SIZE)))
        return self._request("GET", "/api/assets", params)  # type: ignore[no-any-return]

    def folders(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/folders").get("folders", [])  # type: ignore[no-any-return]

    def asset(self, asset_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/assets/{quote(asset_id, safe='')}")  # type: ignore[no-any-return]

    def create_asset(
        self, title: str, config: dict[str, Any], asset_type: str = "dataset", **fields: Any
    ) -> dict[str, Any]:
        """Create an asset, a dataset by default (``description``, ``tags``, ``access``, ``folder`` in ``fields``)."""
        body = {"type": asset_type, "title": title, "config": config, **{k: v for k, v in fields.items() if v is not None}}
        return self._request("POST", "/api/assets", body=body)  # type: ignore[no-any-return]

    def update_asset(self, asset_id: str, **fields: Any) -> dict[str, Any]:
        """Change ``title``, ``description``, ``tags`` or ``access``; returns the updated asset."""
        return self._request("PUT", _asset_path(asset_id), body=fields)  # type: ignore[no-any-return]

    def set_favorite(self, asset_id: str, favorite: bool) -> None:
        self._request("POST" if favorite else "DELETE", _asset_path(asset_id, "/favorite"))

    def shares(self, asset_id: str) -> list[dict[str, Any]]:
        """Users and teams the asset is shared with (needs manage permission)."""
        return self._request("GET", _asset_path(asset_id, "/shares"))  # type: ignore[no-any-return]

    def put_share(self, asset_id: str, principal_type: str, principal_id: str, permission: str) -> None:
        """Share with a ``user`` or ``team`` as ``view``, ``edit`` or ``manage`` (replaces an existing share)."""
        body = {"principal_type": principal_type, "principal_id": principal_id, "permission": permission}
        self._request("PUT", _asset_path(asset_id, "/shares"), body=body)

    def delete_share(self, asset_id: str, principal_type: str, principal_id: str) -> None:
        suffix = f"/shares/{quote(principal_type, safe='')}/{quote(principal_id, safe='')}"
        self._request("DELETE", _asset_path(asset_id, suffix))

    def teams(self) -> list[dict[str, Any]]:
        """Teams of the caller's organisation that the caller can see."""
        return self._request("GET", "/api/teams")  # type: ignore[no-any-return]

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
        if method not in METHODS:
            raise ValueError(f"unsupported method {method}")
        url = self.base_url + path
        if query:
            url += "?" + urlencode(query)
        payload = json.dumps(body).encode("utf-8") if body is not None and method in ("POST", "PUT") else None
        response = self.transport.request(method, url, payload)
        status, content = response.status, response.content
        if not 200 <= status < 300:
            message = error_message(content) or response.error or f"HTTP {status}"
            raise ApiError(status, message)
        try:
            return json.loads(content.decode("utf-8")) if content else None
        except (UnicodeDecodeError, ValueError) as exc:
            raise ApiError(status, f"respons bukan JSON yang valid: {exc}") from exc


def _asset_path(asset_id: str, suffix: str = "") -> str:
    return f"/api/assets/{quote(asset_id, safe='')}{suffix}"


def _query(**params: Any) -> dict[str, str]:
    """Query params without the None values; booleans as ``true``/``false``."""
    out: dict[str, str] = {}
    for key, value in params.items():
        if value is None:
            continue
        out[key] = ("true" if value else "false") if isinstance(value, bool) else str(value)
    return out
