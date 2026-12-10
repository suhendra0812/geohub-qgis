"""Change detection: compare local GeoPackage rows against the stored baseline."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class Baseline:
    geohub_id: str
    version: int
    hash: str
    props: dict


@dataclass(frozen=True)
class LocalRow:
    geohub_id: str
    wkb: bytes | None
    geometry: dict | None  # GeoJSON as read from the GPKG
    attrs: dict
    geomtype: str | None
    layer_type: str  # layer's dominant_type


@dataclass(frozen=True)
class Change:
    kind: Literal["create", "update", "delete"]
    geohub_id: str
    base_version: int | None
    row: LocalRow | None
    changed_props: dict


def row_hash(wkb: bytes | None, attrs: Mapping[str, Any]) -> str:
    """sha256 over the geometry bytes and the canonical JSON of the attributes.

    Callers must pass attributes with read-only fields already removed.
    """
    h = hashlib.sha256()
    h.update(wkb or b"")
    h.update(json.dumps(dict(attrs), sort_keys=True, separators=(",", ":"), default=str).encode())
    return h.hexdigest()


def detect_changes(
    rows: Iterable[LocalRow], baselines: Mapping[str, Baseline], readonly: set[str]
) -> list[Change]:
    changes: list[Change] = []
    seen: set[str] = set()
    for row in rows:
        seen.add(row.geohub_id)
        attrs = {k: v for k, v in row.attrs.items() if k not in readonly}
        base = baselines.get(row.geohub_id)
        if base is None:
            props = {k: v for k, v in attrs.items() if v is not None}
            changes.append(Change("create", row.geohub_id, None, row, props))
            continue
        if row_hash(row.wkb, attrs) == base.hash:
            continue
        # Only the row's writable columns are compared, so a baseline key that is
        # read-only or has no column is never pushed as ``{key: None}``.
        changed = {k: v for k, v in attrs.items() if v != base.props.get(k)}
        changes.append(Change("update", row.geohub_id, base.version, row, changed))
    for gid, base in baselines.items():
        if gid not in seen:
            changes.append(Change("delete", gid, base.version, None, {}))
    return changes
