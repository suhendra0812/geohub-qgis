"""GeoHub OGC layer sources: build, recognise and re-key them. Pure, no QGIS imports.

A GeoHub dataset is added as an OAPIF layer whose source is
``url='<portal>/ogc' typename='<asset id>' authcfg='<config id>'``. QGIS may
reorder the parameters or add its own when it saves a project, so sources are
parsed as key/value pairs rather than compared as strings.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from geohub_client.urls import same_portal

_PAIR = re.compile(r"(\w+)=(?:'((?:[^'\\]|\\.)*)'|(\S+))")
_AUTHCFG = re.compile(r"\bauthcfg=(?:'(?:[^'\\]|\\.)*'|\S+)")


def ogc_layer_uri(base_url: str, asset_id: str, authcfg: str) -> str:
    return f"url='{base_url.rstrip('/')}/ogc' typename='{asset_id}' authcfg='{authcfg}'"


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
    params = parse_source(source)
    url, typename = params.get("url", ""), params.get("typename", "")
    if not typename or not url.rstrip("/").endswith("/ogc"):
        return None
    portal = url.rstrip("/")[: -len("/ogc")]
    for name, base_url in connections:
        if same_portal(base_url, portal):
            return LayerTarget(name, typename, params.get("authcfg", ""))
    return None


def with_authcfg(source: str, authcfg: str) -> str:
    """``source`` with its ``authcfg`` replaced (or added)."""
    value = f"authcfg='{authcfg}'"
    if _AUTHCFG.search(source):
        return _AUTHCFG.sub(lambda _m: value, source, count=1)
    return f"{source.rstrip()} {value}"


def portal_item_url(base_url: str, asset_id: str) -> str:
    """The asset's details page in the GeoHub web app (the Catalogue)."""
    return f"{base_url.rstrip('/')}/catalogue/item/{asset_id}"
