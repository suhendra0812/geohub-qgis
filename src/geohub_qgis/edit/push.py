"""Turn detected changes into sync ops and classify the server's per-op results."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..offline.geometry import restore_type
from .changes import Change

MAX_OPS = 1000


def build_ops(changes: list[Change]) -> list[dict]:
    ops: list[dict] = []
    for c in changes:
        if c.kind == "delete":
            ops.append({"op": "delete", "id": c.geohub_id, "base_version": c.base_version})
            continue
        row = c.row
        op: dict = {"op": "upsert", "id": c.geohub_id}
        if c.base_version is not None:
            op["base_version"] = c.base_version
        op["geometry"] = restore_type(row.geometry, row.geomtype or row.layer_type)
        op["properties"] = c.changed_props
        ops.append(op)
    return ops


def change_counts(changes: list[Change]) -> dict[str, int]:
    """Number of creates, updates and deletes, for the push summary."""
    counts = {"create": 0, "update": 0, "delete": 0}
    for c in changes:
        counts[c.kind] += 1
    return counts


def batches(ops: list[dict], size: int = MAX_OPS) -> list[list[dict]]:
    return [ops[i : i + size] for i in range(0, len(ops), size)]


@dataclass
class PushOutcome:
    accepted: list[tuple[str, int | None]] = field(default_factory=list)
    conflicts: list[tuple[str, dict]] = field(default_factory=list)
    rejected: list[tuple[str, str, str]] = field(default_factory=list)


def classify(results: list[dict]) -> PushOutcome:
    out = PushOutcome()
    for r in results:
        status = r.get("status")
        if status == "ok":
            out.accepted.append((r["id"], r.get("version")))
        elif status == "conflict":
            out.conflicts.append((r["id"], r.get("server") or {}))
        elif status in ("denied", "error"):
            out.rejected.append((r["id"], status, r.get("message") or ""))
    return out
