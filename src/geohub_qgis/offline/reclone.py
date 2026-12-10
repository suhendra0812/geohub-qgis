"""Re-clone planning: carry pending local changes over to a fresh clone.

Pure logic, no QGIS imports. The fresh clone holds the server's current state;
each pending change of the old clone is re-applied on top of it by
``geohub_id``. Baselines of carried updates and deletes keep the *old* base
version, so a server edit made since the old clone's last sync still comes
back as a conflict on the next push instead of being overwritten silently.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from ..edit.changes import Baseline, Change, LocalRow, row_hash
from .geometry import restore_type


@dataclass
class CarryPlan:
    upserts: list[dict] = field(default_factory=list)  # features ({id, geometry, properties}) to write
    deletes: list[str] = field(default_factory=list)  # rows to remove from the fresh clone
    versions: dict[str, int | None] = field(default_factory=dict)  # geohub_version of written rows
    baselines: dict[str, Baseline] = field(default_factory=dict)  # baselines to store afterwards


def geometry_changed(row: LocalRow, base: Baseline) -> bool:
    """True if the row's geometry differs from the baseline's (attributes aside)."""
    return row_hash(row.wkb, base.props) != base.hash


def row_feature(row: LocalRow, geometry_from: LocalRow | None = None, properties: dict | None = None) -> dict:
    """A GeoJSON-like feature for ``row`` with its original geometry type restored."""
    src = geometry_from or row
    geometry = restore_type(src.geometry, src.geomtype or src.layer_type or None)
    return {"id": row.geohub_id, "geometry": geometry, "properties": dict(row.attrs if properties is None else properties)}


def plan_carry_over(
    changes: list[Change],
    old_baselines: Mapping[str, Baseline],
    fresh_rows: Mapping[str, LocalRow],
    fresh_baselines: Mapping[str, Baseline],
) -> CarryPlan:
    plan = CarryPlan()
    for change in changes:
        gid = change.geohub_id
        old = old_baselines.get(gid)
        fresh = fresh_rows.get(gid)
        fresh_base = fresh_baselines.get(gid)
        if change.kind == "create":
            plan.upserts.append(row_feature(change.row))
            plan.versions[gid] = fresh_base.version if fresh_base else None
        elif change.kind == "update":
            row = change.row
            if fresh is None or fresh_base is None:
                # Gone from the server view: keep the old baseline, so the push
                # reports a conflict (deleted) or a denial (out of scope).
                plan.upserts.append(row_feature(row))
                plan.versions[gid] = old.version
                plan.baselines[gid] = old
                continue
            props = {**fresh.attrs, **change.changed_props}
            geom_src = row if geometry_changed(row, old) else fresh
            plan.upserts.append(row_feature(fresh, geometry_from=geom_src, properties=props))
            plan.versions[gid] = old.version
            plan.baselines[gid] = Baseline(gid, old.version, fresh_base.hash, fresh_base.props)
        elif fresh_base is not None:  # delete of a row the server still has
            plan.deletes.append(gid)
            plan.baselines[gid] = Baseline(gid, old.version, fresh_base.hash, fresh_base.props)
    return plan
