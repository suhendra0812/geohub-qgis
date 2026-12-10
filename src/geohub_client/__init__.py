"""GeoHub REST API client.

Synchronous and stdlib-only, so it vendors cleanly into a stock QGIS install
(``scripts/make_zip.py`` copies it to ``geohub_qgis/_vendor``). No QGIS
imports: the QGIS plugin passes a transport built on QGIS networking.

    from geohub_client import GeoHubClient

    client = GeoHubClient("https://geohub.example", transport)
    me = client.me()
"""

from geohub_client._version import __version__ as __version__
from geohub_client.client import PAGE_SIZE, GeoHubClient
from geohub_client.errors import ApiError
from geohub_client.transport import Response, Transport

__all__ = ["PAGE_SIZE", "ApiError", "GeoHubClient", "Response", "Transport"]
