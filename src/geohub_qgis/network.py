"""QGIS transport for ``geohub_client``.

Requests go through ``QgsBlockingNetworkRequest`` so QGIS proxy and SSL
settings apply and the API key is added by the Auth Manager (``authcfg``);
the key itself never passes through the plugin. Blocking: call it from a
``QgsTask`` or a browser worker thread, never on the UI thread.
"""

from __future__ import annotations

from qgis.core import QgsBlockingNetworkRequest
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from geohub_client import GeoHubClient, Response


class QgisTransport:
    def __init__(self, authcfg: str) -> None:
        self.authcfg = authcfg

    def request(self, method: str, url: str, body: bytes | None = None) -> Response:
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"Accept", b"application/json")
        blocking = QgsBlockingNetworkRequest()
        blocking.setAuthCfg(self.authcfg)
        if method in ("POST", "PUT"):
            request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        if method == "GET":
            blocking.get(request, True)
        elif method == "POST":
            blocking.post(request, body or b"", True)
        elif method == "PUT":
            blocking.put(request, body or b"")
        elif method == "DELETE":
            blocking.deleteResource(request)
        else:
            raise ValueError(f"unsupported method {method}")
        reply = blocking.reply()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        return Response(
            status=int(status) if status is not None else 0,
            content=bytes(reply.content()),
            error=blocking.errorMessage() or "",
        )


def make_client(base_url: str, authcfg: str) -> GeoHubClient:
    """Client for a portal, authenticated by the Auth Manager config ``authcfg``."""
    return GeoHubClient(base_url, QgisTransport(authcfg))
