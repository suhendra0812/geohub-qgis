"""Conflict records and resolution rules. Pure logic, no QGIS imports.

A conflict row keeps the server's copy of the feature as returned by push
(``server`` of a ``conflict`` result) or as delivered by pull: a GeoJSON
Feature with ``id``, ``version``, ``deleted``, ``geometry`` and ``properties``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from ..offline.layout import cell_value
from .changes import Baseline
from .pull import Incoming


def server_record(change: Incoming) -> dict:
    """The server copy stored for a pull conflict (same shape as push's ``server``)."""
    feature = change.feature or {}
    return {
        "type": "Feature",
        "id": change.id,
        "version": change.version,
        "deleted": change.deleted,
        "geometry": None if change.deleted else feature.get("geometry"),
        "properties": {} if change.deleted else dict(feature.get("properties") or {}),
    }


def server_deleted(server: dict) -> bool:
    return bool(server.get("deleted"))


def server_version(server: dict) -> int:
    return int(server.get("version") or 0)


def keep_mine_baseline(
    geohub_id: str,
    server: dict,
    readonly: set[str],
    columns: Iterable[str],
    local: Mapping[str, Any] | None = None,
    kinds: Mapping[str, str] | None = None,
) -> Baseline | None:
    """Baseline after *Pakai versi saya*: the server's copy at the server's version.

    The local row stays pending, and the next push sends every attribute in
    which it differs from the server copy (plus its geometry) with the server
    version as ``base_version``: an intentional overwrite that leaves the
    server equal to the local row for the fields the clone holds. (Keeping the
    old props would push only the locally edited attributes, and attributes
    changed only on the server would silently differ between the clone and the
    server afterwards.) The empty hash never matches, so the row stays pending
    even if it equals the copy.

    ``columns`` are the clone's attribute columns (the local row's ``attrs``
    keys). Server properties the clone cannot hold (dropped reserved names,
    properties added after cloning) are left out, so the push never sends them
    as ``null`` and other users' values stay. Read-only fields are left out
    too: they are never pushed.

    ``local`` (the local row's attributes) and ``kinds`` (column -> kind) leave
    out server values the column cannot hold: when the local cell is empty and
    the server value cannot be converted to the column's type (e.g. text in an
    integer column), the empty cell only means the clone could not store it, so
    "mine" must not push it as ``null`` over the server's value.

    If the server deleted the row, the baseline is dropped instead: the row is
    then pushed as a create with all its attributes, which recreates it.
    """
    if server_deleted(server):
        return None
    keep = set(columns) - set(readonly)
    props = {k: v for k, v in (server.get("properties") or {}).items() if k in keep}
    if local is not None and kinds:
        props = {k: v for k, v in props.items() if not _unstorable(v, local.get(k), kinds.get(k))}
    return Baseline(geohub_id, server_version(server), "", props)


def _unstorable(server_value: Any, local_value: Any, kind: str | None) -> bool:
    """A non-null server value the (empty) local column of ``kind`` cannot hold."""
    return local_value is None and server_value is not None and kind is not None and cell_value(kind, server_value) is None
