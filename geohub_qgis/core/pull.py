"""Pull merge planning: decide what to apply locally for each server change.

Pure logic, no QGIS imports. Nothing local is overwritten automatically when
the row has local edits; such rows are reported as conflicts for the user.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from geohub_qgis.core.changes import Baseline


@dataclass(frozen=True)
class Incoming:
    id: str
    version: int
    deleted: bool
    feature: dict | None  # one entry of pull "changes"


@dataclass
class PullPlan:
    upsert: list[Incoming] = field(default_factory=list)
    delete: list[str] = field(default_factory=list)
    conflicts: list[Incoming] = field(default_factory=list)


def plan_pull(
    incoming: list[Incoming],
    baselines: Mapping[str, Baseline],
    locally_changed: set[str],
) -> PullPlan:
    plan = PullPlan()
    for change in incoming:
        base = baselines.get(change.id)
        if change.id not in locally_changed:
            if change.deleted:
                # A tombstone for a row we never cloned has nothing to delete.
                if base is not None:
                    plan.delete.append(change.id)
            else:
                plan.upsert.append(change)
            continue

        # Local edits exist for this row. Without a baseline the server
        # version cannot be compared, so this is treated as a conflict too.
        if base is None or change.version != base.version:
            plan.conflicts.append(change)
        # Same version as the baseline: the server has nothing new, skip.
    return plan
