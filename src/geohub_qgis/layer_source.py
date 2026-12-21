"""GeoHub layer sources: build, recognise and re-key them. Pure, no QGIS imports.

A GeoHub dataset is added to a project in one of two forms:

- a feature layer, an OAPIF layer whose source is
  ``url='<portal>/ogc' typename='<asset id>' authcfg='<config id>'``;
- a vector tile layer (for large datasets), whose source is
  ``type=xyz&url=<portal>/api/tiles/<asset id>/{z}/{x}/{y}.pbf&zmin=0&zmax=14&authcfg=<config id>``.

QGIS may reorder the parameters or add its own when it saves a project, so
sources are parsed as key/value pairs rather than compared as strings.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import unquote

from geohub_client.urls import same_portal

OGC_PROVIDER = "OAPIF"
TILE_PROVIDER = "xyzvectortiles"
# Datasets with at least this many features open as vector tiles by default.
LARGE_FEATURE_COUNT = 50_000
TILE_MAX_ZOOM = 14  # beyond this QGIS over-zooms the z14 tiles

_PAIR = re.compile(r"(\w+)=(?:'((?:[^'\\]|\\.)*)'|(\S+))")
_AUTHCFG = re.compile(r"\bauthcfg=(?:'(?:[^'\\]|\\.)*'|\S+)")
_TILE_AUTHCFG = re.compile(r"(?<![\w])authcfg=[^&]*")
_TILE_PATH = re.compile(r"^(?P<portal>.+)/api/tiles/(?P<asset>[^/]+)/\{z\}/\{x\}/\{y\}")


def ogc_layer_uri(base_url: str, asset_id: str, authcfg: str) -> str:
    return f"url='{base_url.rstrip('/')}/ogc' typename='{asset_id}' authcfg='{authcfg}'"


def vector_tile_uri(base_url: str, asset_id: str, authcfg: str, max_zoom: int = TILE_MAX_ZOOM) -> str:
    """The source of a vector tile layer for a dataset (GeoHub serves MVT at ``/api/tiles``)."""
    url = f"{base_url.rstrip('/')}/api/tiles/{asset_id}/{{z}}/{{x}}/{{y}}.pbf"
    uri = f"type=xyz&url={url}&zmin=0&zmax={max_zoom}"
    return f"{uri}&authcfg={authcfg}" if authcfg else uri


def prefer_tiles(asset: dict) -> bool:
    """True for a dataset large enough that vector tiles beat loading every feature."""
    count = asset.get("feature_count")
    return isinstance(count, int) and count >= LARGE_FEATURE_COUNT


def is_tile_source(source: str) -> bool:
    return source.startswith("type=xyz&") and "&url=" in source


def parse_tile_source(source: str) -> dict[str, str]:
    """The ``key=value`` pairs of a vector tile source (``&``-separated, values percent-decoded)."""
    out: dict[str, str] = {}
    for part in (source or "").split("&"):
        key, sep, value = part.partition("=")
        if sep:
            out[key] = unquote(value)
    return out


def parse_source(source: str) -> dict[str, str]:
    """The ``key='value'`` (or ``key=value``) pairs of a provider source string."""
    out: dict[str, str] = {}
    for match in _PAIR.finditer(source or ""):
        quoted, bare = match.group(2), match.group(3)
        out[match.group(1)] = quoted.replace("\\'", "'") if quoted is not None else bare
    return out


@dataclass(frozen=True)
class LayerTarget:
    """The GeoHub dataset behind a layer."""

    connection: str  # connection name
    asset_id: str
    authcfg: str


def match_layer(source: str, connections: Iterable[tuple[str, str]]) -> LayerTarget | None:
    """The dataset an OAPIF ``source`` points at, given ``(name, base_url)`` connections.

    The connection whose portal serves ``<base_url>/ogc`` wins; None when the
    source is not a GeoHub layer of any connection.
    """
    if is_tile_source(source):
        params = parse_tile_source(source)
        found = _TILE_PATH.match(params.get("url", ""))
        if not found:
            return None
        portal, asset_id = found["portal"], found["asset"]
    else:
        params = parse_source(source)
        url, asset_id = params.get("url", ""), params.get("typename", "")
        if not asset_id or not url.rstrip("/").endswith("/ogc"):
            return None
        portal = url.rstrip("/")[: -len("/ogc")]
    for name, base_url in connections:
        if same_portal(base_url, portal):
            return LayerTarget(name, asset_id, params.get("authcfg", ""))
    return None


def with_authcfg(source: str, authcfg: str) -> str:
    """``source`` with its ``authcfg`` replaced (or added)."""
    if is_tile_source(source):
        if _TILE_AUTHCFG.search(source):
            return _TILE_AUTHCFG.sub(lambda _m: f"authcfg={authcfg}", source, count=1)
        return f"{source}&authcfg={authcfg}"
    value = f"authcfg='{authcfg}'"
    if _AUTHCFG.search(source):
        return _AUTHCFG.sub(lambda _m: value, source, count=1)
    return f"{source.rstrip()} {value}"


def portal_item_url(base_url: str, asset_id: str) -> str:
    """The asset's details page in the GeoHub web app (the Catalogue)."""
    return f"{base_url.rstrip('/')}/catalogue/item/{asset_id}"
