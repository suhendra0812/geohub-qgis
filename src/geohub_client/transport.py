"""The seam between the client and the network.

The client builds URLs and decodes JSON; a transport only moves bytes. The
QGIS plugin supplies a transport on ``QgsBlockingNetworkRequest`` (see
``geohub_qgis.network``) so QGIS proxy/SSL settings apply and the Auth
Manager adds the API key; tests supply a stub.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Response:
    """What a transport returns. ``status`` is 0 when no HTTP response arrived."""

    status: int
    content: bytes = b""
    error: str = ""  # the transport's own error text (network failure, TLS, ...)


class Transport(Protocol):
    def request(self, method: str, url: str, body: bytes | None = None) -> Response:
        """Send one request with ``Accept: application/json``.

        ``method`` is GET, POST, PUT or DELETE. ``body`` (POST and PUT) is
        JSON and must be sent with ``Content-Type: application/json``.
        """
        ...
