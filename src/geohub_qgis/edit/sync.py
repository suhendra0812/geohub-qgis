"""Push, pull, conflict resolution and re-clone of a GeoHub clone.

The functions taking a ``client`` do network calls and must run in a
``QgsTask`` (``SyncTask``), never on the UI thread; they only touch the
GeoPackage, never the QGIS project. The project helpers at the end are for
the main thread (``QgsTask.finished`` or UI handlers).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass, field
from typing import Literal

from osgeo import ogr
from qgis.core import QgsFeedback, QgsProject, QgsTask, QgsVectorLayer

from geohub_client import ApiError, GeoHubClient
from geohub_client.urls import same_portal

from ..i18n import tx
from ..network import make_client
from ..offline.clone import (
    CLONE_PROPERTY,
    PULL_PAGE,
    CloneCanceled,
    CloneInfo,
    _baseline,
    _gdal_exceptions,
    _gpkg_layer,
    _id_index,
    _remove_gpkg,
    clone_column_kinds,
    clone_dataset,
    clone_layers,
    layer_clone_path,
    open_clone,
    read_only_group_name,
    read_only_group_names,
    read_rows,
    unidentified_rows,
    update_meta,
    write_rows,
)
from ..offline.layout import GEOHUB_GEOMTYPE, GEOHUB_VERSION
from ..offline.reclone import plan_carry_over
from ..settings import Connection, get_connection
from .changes import Change, LocalRow, detect_changes
from .conflicts import keep_mine_baseline, server_deleted, server_record, server_version
from .pull import Incoming, PullPlan, plan_pull
from .push import MAX_OPS, PushOutcome, batches, build_ops, classify


class SyncError(Exception):
    """A sync step that cannot run; the message is shown to the user."""


def api_error_text(exc: Exception) -> str:
    if isinstance(exc, ApiError):
        return f"{exc.status}: {exc.message}" if exc.status else exc.message
    return str(exc) or exc.__class__.__name__


def client_for_clone(path: str) -> GeoHubClient:
    """Client for the connection the clone was made with (by name).

    The connection must still point at the clone's portal: a connection of the
    same name re-pointed at another portal would send this clone's edits (and
    its dataset id) there.
    """
    meta = open_clone(path)
    conn = get_connection(meta.connection)
    if conn is None:
        raise SyncError(tx(f"Koneksi '{meta.connection}' tidak ditemukan. Hubungkan lagi lewat GeoHub > Hubungkan….", f"Connection '{meta.connection}' was not found. Connect again via GeoHub > Connect…."))
    if meta.portal_url and not same_portal(conn.base_url, meta.portal_url):
        raise SyncError(
            tx(
f"Koneksi '{meta.connection}' sekarang mengarah ke {conn.base_url}, sedangkan clone ini dibuat dari "
            f"{meta.portal_url}. Hubungkan lagi koneksi '{meta.connection}' ke {meta.portal_url} lewat "
            "GeoHub > Hubungkan…."
, f"Connection '{meta.connection}' now points to {conn.base_url}, but this clone was made from {meta.portal_url}. Reconnect '{meta.connection}' to {meta.portal_url} via GeoHub > Connect….")
        )
    if not conn.authcfg:
        raise SyncError(tx(f"Koneksi '{meta.connection}' sudah keluar. Masuk lagi lewat klik kanan koneksi > Masuk….", f"Connection '{meta.connection}' is signed out. Right-click the connection > Sign in…."))
    return make_client(conn.base_url, conn.authcfg)


# ---------------------------------------------------------------- conflicts table


def conflict_rows(path: str) -> dict[str, tuple[dict, str]]:
    """geohub_id -> (server copy, source) of the open conflicts."""
    with closing(sqlite3.connect(path)) as db:
        return {
            gid: (json.loads(server or "{}"), source)
            for gid, server, source in db.execute("SELECT geohub_id, server, source FROM geohub_conflicts")
        }


def _store_conflicts(db: sqlite3.Connection, items: list[tuple[str, dict]], source: str) -> None:
    db.executemany(
        "INSERT OR REPLACE INTO geohub_conflicts (geohub_id, server, source) VALUES (?, ?, ?)",
        [(gid, json.dumps(server), source) for gid, server in items],
    )


@dataclass
class ConflictItem:
    geohub_id: str
    source: str  # 'push' | 'pull'
    server: dict
    mine: LocalRow | None  # None when the row was deleted locally


def list_conflicts(path: str) -> list[ConflictItem]:
    rows, _ = read_rows(path)
    by_id = {r.geohub_id: r for r in rows}
    return [ConflictItem(gid, source, server, by_id.get(gid)) for gid, (server, source) in sorted(conflict_rows(path).items())]


# ---------------------------------------------------------------- push


@dataclass
class PushResult(PushOutcome):
    sent: int = 0  # ops the server answered
    total: int = 0  # ops planned
    skipped: list[str] = field(default_factory=list)  # pending rows held back by an open conflict
    error: str | None = None  # why the push stopped early (remaining ops stay pending)
    unidentified: int = 0  # rows without geohub_id: never pushed


def pending_changes(path: str) -> tuple[list[Change], list[str]]:
    """Changes a push would send, and the pending ids held back by open conflicts."""
    meta = open_clone(path)
    rows, baselines = read_rows(path)
    changes = detect_changes(rows, baselines, set(meta.readonly_fields))
    held = set(conflict_rows(path))
    return [c for c in changes if c.geohub_id not in held], sorted(c.geohub_id for c in changes if c.geohub_id in held)


def push_clone(path: str, client: GeoHubClient, feedback: QgsFeedback, batch_size: int = MAX_OPS) -> PushResult:
    """Send pending changes in batches; each batch's results are applied before the next is sent.

    A failing request stops the push: batches already answered stay applied
    and everything else stays pending, so pushing again sends only the rest.
    """
    meta = open_clone(path)
    readonly = set(meta.readonly_fields)
    changes, held = pending_changes(path)
    by_id = {c.geohub_id: c for c in changes}
    ops = build_ops(changes)
    result = PushResult(total=len(ops), skipped=held, unidentified=unidentified_rows(path))
    chunks = batches(ops, batch_size)
    for n, chunk in enumerate(chunks):
        if feedback.isCanceled():
            result.error = tx("Dibatalkan.", 'Canceled.')
            break
        try:
            response = client.push(meta.asset_id, chunk) or {}
        except ApiError as exc:
            result.error = api_error_text(exc)
            break
        outcome = classify(response.get("results") or [])
        _apply_push_outcome(path, readonly, outcome, by_id, {op["id"]: op for op in chunk})
        result.accepted += outcome.accepted
        result.conflicts += outcome.conflicts
        result.rejected += outcome.rejected
        result.sent += len(chunk)
        feedback.setProgress(100.0 * (n + 1) / len(chunks))
    return result


def _apply_push_outcome(
    path: str, readonly: set[str], outcome: PushOutcome, changes: dict[str, Change], ops: dict[str, dict]
) -> None:
    baselines, dropped, versions = [], [], {}
    for gid, version in outcome.accepted:
        change = changes.get(gid)
        if change is None or gid not in ops:
            continue
        if change.kind == "delete":
            dropped.append(gid)
        elif version is not None:
            # The row as read before sending is what the server now holds.
            base = _baseline(change.row, int(version), readonly)
            baselines.append((gid, base.version, base.hash, json.dumps(base.props, sort_keys=True)))
            geometry = ops[gid].get("geometry")
            versions[gid] = (int(version), geometry.get("type") if geometry else None)
    # Baselines first: if the row update below is lost, the row is merely
    # showing a stale geohub_version, never re-sent.
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany("DELETE FROM geohub_baseline WHERE geohub_id = ?", [(g,) for g in dropped])
        db.executemany(
            "INSERT OR REPLACE INTO geohub_baseline (geohub_id, version, hash, props) VALUES (?, ?, ?, ?)", baselines
        )
        db.executemany("DELETE FROM geohub_conflicts WHERE geohub_id = ?", [(g,) for g, _ in outcome.accepted])
        _store_conflicts(db, outcome.conflicts, "push")
    _set_row_versions(path, versions)


def _set_row_versions(path: str, versions: dict[str, tuple[int, str | None]]) -> None:
    """Set ``geohub_version`` (and a missing ``geohub_geomtype``) on rows by id.

    Done through OGR: the GeoPackage triggers need its SQL functions.
    """
    if not versions:
        return
    layers = clone_layers(path)
    index = _id_index(path, layers)
    with _gdal_exceptions():
        ds = ogr.Open(path, 1)
        try:
            ds.StartTransaction()
            for gid, (version, geomtype) in versions.items():
                hit = index.get(gid)
                if hit is None:
                    continue
                layer = ds.GetLayerByName(layers[hit[0]])
                feature = layer.GetFeature(hit[1])
                feature.SetFieldInteger64(feature.GetFieldIndex(GEOHUB_VERSION), version)
                if geomtype and not feature.IsFieldSetAndNotNull(GEOHUB_GEOMTYPE):
                    feature.SetField(GEOHUB_GEOMTYPE, geomtype)
                layer.SetFeature(feature)
            ds.CommitTransaction()
        finally:
            ds = None


def remove_local(path: str, ids: list[str]) -> None:
    """*Hapus dari salinan lokal*: drop rows (and their baselines/conflicts) from the clone only."""
    write_rows(path, [], list(ids), {})
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany("DELETE FROM geohub_conflicts WHERE geohub_id = ?", [(g,) for g in ids])


# ---------------------------------------------------------------- pull


@dataclass
class PullResult(PullPlan):
    can_write_before: bool = False
    can_write: bool = False
    new_layers: list[str] = field(default_factory=list)  # layers created for new geometry families


def pull_clone(path: str, client: GeoHubClient, feedback: QgsFeedback) -> PullResult:
    """Fetch server changes since the stored cursor and merge them without touching pending rows."""
    meta = open_clone(path)
    cursor = meta.cursor
    incoming: dict[str, Incoming] = {}
    can_write: bool | None = None
    while True:
        if feedback.isCanceled():
            raise CloneCanceled()
        page = client.pull(meta.asset_id, cursor, PULL_PAGE)
        if can_write is None:
            can_write = bool(page.get("can_write"))
        for change in page.get("changes") or []:
            gid = str(change["id"])
            incoming.pop(gid, None)  # keep server order, last change wins
            incoming[gid] = Incoming(gid, int(change["version"]), bool(change.get("deleted")), change.get("feature"))
        cursor = int(page.get("cursor") or cursor)
        feedback.setProgress(min(60.0, feedback.progress() + 5))
        if not page.get("has_more"):
            break

    rows, baselines = read_rows(path)
    locally = {c.geohub_id for c in detect_changes(rows, baselines, set(meta.readonly_fields))}
    locally |= set(conflict_rows(path))
    # Rows without local edits are always replaced, also the clone's own pushes
    # coming back: the server merged them, so its copy is the truth.
    plan = plan_pull(list(incoming.values()), baselines, locally)
    upserts = [{**(c.feature or {}), "id": c.id} for c in plan.upsert]
    # The clone's layers may stay in edit mode while this runs: a row saved
    # after read_rows above is not overwritten but becomes a pull conflict.
    late: list[str] = []
    new_layers = write_rows(
        path, upserts, plan.delete, {c.id: c.version for c in plan.upsert}, guard=baselines, held=late
    )
    if late:
        held = set(late)
        plan = PullPlan(
            [c for c in plan.upsert if c.id not in held],
            [g for g in plan.delete if g not in held],
            plan.conflicts + [incoming[g] for g in late],
        )
    feedback.setProgress(90)
    with closing(sqlite3.connect(path)) as db, db:
        _store_conflicts(db, [(c.id, server_record(c)) for c in plan.conflicts], "pull")
    values = {"cursor": str(cursor), "can_write": "true" if can_write else "false"}
    if can_write:
        values["imported"] = "false"  # writable means it is no longer imported (detached)
    update_meta(path, values)
    feedback.setProgress(100)
    return PullResult(plan.upsert, plan.delete, plan.conflicts, meta.can_write, bool(can_write), new_layers)


# ---------------------------------------------------------------- resolve


def resolve_conflict(path: str, geohub_id: str, keep: Literal["server", "mine"]) -> None:
    """*Pakai versi server* / *Pakai versi saya* for one conflict row, then drop the conflict."""
    conflicts = conflict_rows(path)
    if geohub_id not in conflicts:
        raise SyncError(tx(f"Tidak ada konflik untuk {geohub_id}.", f"No conflict for {geohub_id}."))
    server, _source = conflicts[geohub_id]
    version = server_version(server)
    if keep == "server":
        if server_deleted(server):
            write_rows(path, [], [geohub_id], {})
        else:
            feature = {"id": geohub_id, "geometry": server.get("geometry"), "properties": server.get("properties") or {}}
            write_rows(path, [feature], [], {geohub_id: version})
    elif keep == "mine":
        # Only the clone's columns: server properties it cannot hold must not be pushed as null.
        mine = next((r for r in read_rows(path)[0] if r.geohub_id == geohub_id), None)
        kinds = clone_column_kinds(path)
        columns = set(mine.attrs) if mine is not None else set(kinds)
        base = keep_mine_baseline(
            geohub_id, server, set(open_clone(path).readonly_fields), columns,
            local=mine.attrs if mine is not None else None, kinds=kinds,
        )  # fmt: skip
        with closing(sqlite3.connect(path)) as db, db:
            if base is None:
                db.execute("DELETE FROM geohub_baseline WHERE geohub_id = ?", (geohub_id,))
            else:
                db.execute(
                    "INSERT OR REPLACE INTO geohub_baseline (geohub_id, version, hash, props) VALUES (?, ?, ?, ?)",
                    (geohub_id, base.version, base.hash, json.dumps(base.props, sort_keys=True)),
                )
        if base is not None:
            _set_row_versions(path, {geohub_id: (base.version, None)})
    else:
        raise ValueError(f"keep must be 'server' or 'mine', not {keep!r}")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM geohub_conflicts WHERE geohub_id = ?", (geohub_id,))


# ---------------------------------------------------------------- re-clone


def reclone(path: str, client: GeoHubClient, feedback: QgsFeedback) -> CloneInfo:
    """*Clone ulang*: rebuild the clone from the server, carrying pending changes over by ``geohub_id``.

    The new clone is built next to the old file, then the old file is moved to
    ``<path>.bak``, the new one takes its place and the backup is removed. The
    file must not be open in QGIS (remove its layers from the project first).
    """
    meta = open_clone(path)
    rows, baselines = read_rows(path)
    changes = detect_changes(rows, baselines, set(meta.readonly_fields))
    pending = {c.geohub_id for c in changes}
    carried_conflicts = {gid: v for gid, v in conflict_rows(path).items() if gid in pending}
    folder = os.path.dirname(os.path.abspath(path))
    work = tempfile.mkdtemp(prefix=".geohub-reclone-", dir=folder)
    try:
        # clone_dataset reads only the connection name and portal URL; the client authenticates.
        conn = Connection(meta.connection, meta.portal_url, "")
        info = clone_dataset(client, conn, meta.asset_id, work, feedback)
        fresh_rows, fresh_baselines = read_rows(info.path)
        plan = plan_carry_over(changes, baselines, {r.geohub_id: r for r in fresh_rows}, fresh_baselines)
        write_rows(info.path, plan.upserts, plan.deletes, plan.versions, baselines=False)
        with closing(sqlite3.connect(info.path)) as db, db:
            db.executemany(
                "INSERT OR REPLACE INTO geohub_baseline (geohub_id, version, hash, props) VALUES (?, ?, ?, ?)",
                [(b.geohub_id, b.version, b.hash, json.dumps(b.props, sort_keys=True)) for b in plan.baselines.values()],
            )
            db.executemany(
                "INSERT OR REPLACE INTO geohub_conflicts (geohub_id, server, source) VALUES (?, ?, ?)",
                [(gid, json.dumps(server), source) for gid, (server, source) in carried_conflicts.items()],
            )
        if feedback.isCanceled():
            raise CloneCanceled()
        backup = path + ".bak"
        _remove_gpkg(backup)
        os.replace(path, backup)
        try:
            os.replace(info.path, path)
        except OSError:
            os.replace(backup, path)
            raise
        _remove_gpkg(backup)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return CloneInfo(path, meta.asset_id, clone_layers(path), info.skipped, info.dropped)


# ---------------------------------------------------------------- task


class SyncTask(QgsTask):
    """Runs ``work(feedback)`` in the background; ``on_done(result, error)`` runs on the main thread."""

    def __init__(self, description: str, work, on_done):
        super().__init__(description, QgsTask.Flag.CanCancel)
        self.work = work
        self.on_done = on_done
        self.feedback = QgsFeedback()
        self.feedback.progressChanged.connect(self.setProgress)
        self.result = None
        self.error: Exception | None = None

    def run(self) -> bool:
        try:
            self.result = self.work(self.feedback)
        except Exception as exc:  # noqa: BLE001 - reported to the user in finished()
            self.error = exc
            return False
        return True

    def cancel(self) -> None:
        self.feedback.cancel()
        super().cancel()

    def finished(self, result: bool) -> None:
        self.on_done(self.result, self.error)


# ---------------------------------------------------------------- project (main thread)


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def project_clone_layers(path: str, project: QgsProject | None = None) -> list[QgsVectorLayer]:
    """The project's layers reading from the clone at ``path`` (recognised from their source)."""
    project = project or QgsProject.instance()
    layers = []
    for layer in project.mapLayers().values():
        source = layer_clone_path(layer)
        if source and _same(source, path):
            layers.append(layer)
    return layers


def project_clone_paths(project: QgsProject | None = None) -> list[str]:
    paths: list[str] = []
    for layer in (project or QgsProject.instance()).mapLayers().values():
        value = layer_clone_path(layer)
        if value and not any(_same(value, p) for p in paths):
            paths.append(value)
    return paths


def clone_group(path: str, project: QgsProject | None = None):
    project = project or QgsProject.instance()
    root = project.layerTreeRoot()
    for layer in project_clone_layers(path, project):
        node = root.findLayer(layer.id())
        if node is not None and node.parent() is not None and node.parent() is not root:
            return node.parent()
    return None


def add_new_layers(path: str, names: list[str], project: QgsProject | None = None) -> list[QgsVectorLayer]:
    """Add layers created by a pull (new geometry family) to the clone's group, read-only if needed."""
    project = project or QgsProject.instance()
    meta = open_clone(path)
    group = clone_group(path, project)
    if group is None:
        group = project.layerTreeRoot().insertGroup(0, read_only_group_name(meta.title, meta.can_write))
    added = []
    for name in names:
        layer = _gpkg_layer(path, name)
        if not layer.isValid():
            continue
        layer.setCustomProperty(CLONE_PROPERTY, path)
        layer.setReadOnly(not meta.can_write)
        project.addMapLayer(layer, False)
        group.addLayer(layer)
        added.append(layer)
    return added


def apply_write_access(path: str, project: QgsProject | None = None) -> None:
    """Make the clone's layers and group label follow the stored ``can_write``.

    *Aktifkan edit* after a pull reports write access: layers become
    editable and "(hanya baca)" is removed from the group name.
    """
    project = project or QgsProject.instance()
    meta = open_clone(path)
    for layer in project_clone_layers(path, project):
        layer.setReadOnly(not meta.can_write)  # refused while a layer is in edit mode; edits are kept
    group = clone_group(path, project)
    if group is not None and group.name() in (meta.title, *read_only_group_names(meta.title)):
        group.setName(read_only_group_name(meta.title, meta.can_write))


def reload_clone_layers(path: str, project: QgsProject | None = None) -> list[str]:
    """Show the GeoPackage's current rows in the clone's project layers.

    A layer in edit mode without unsaved edits leaves edit mode for the reload
    and re-enters it, so it does not keep showing rows a sync replaced. A layer
    with unsaved edits keeps its edit buffer (saving it later is a local edit,
    which may overwrite what the sync just brought in); the names of such
    layers are returned so the caller can warn.
    """
    kept: list[str] = []
    for layer in project_clone_layers(path, project):
        if layer.isEditable():
            if layer.isModified():
                kept.append(layer.name())
            else:
                layer.rollBack(True)
                layer.reload()
                layer.startEditing()
        else:
            layer.reload()
        layer.triggerRepaint()
    return kept


@dataclass
class LayerLock:
    """Write state of the clone's layers before ``lock_clone_layers``: layer id -> (read-only, editing)."""

    states: dict[str, tuple[bool, bool]] = field(default_factory=dict)


def lock_clone_layers(path: str, project: QgsProject | None = None) -> LayerLock:
    """Make the clone's layers read-only while a pull writes the GeoPackage.

    Edits buffered during the pull would be saved later over the rows it
    brought in, silently replacing newer server values; blocking edits avoids
    that. Layers in edit mode without unsaved edits leave edit mode (and
    re-enter it on unlock). A layer that still has unsaved edits cannot be made
    read-only and is left alone; the pull turns its later saves into conflicts.
    """
    lock = LayerLock()
    for layer in project_clone_layers(path, project):
        editing = layer.isEditable()
        if editing:
            if layer.isModified():
                continue
            layer.rollBack(True)
        lock.states[layer.id()] = (layer.readOnly(), editing)
        layer.setReadOnly(True)
    return lock


def unlock_clone_layers(lock: LayerLock, project: QgsProject | None = None) -> None:
    """Restore the write state recorded by ``lock_clone_layers`` (layers removed meanwhile are skipped)."""
    project = project or QgsProject.instance()
    for layer_id, (read_only, editing) in lock.states.items():
        layer = project.mapLayer(layer_id)
        if not isinstance(layer, QgsVectorLayer):
            continue
        layer.setReadOnly(read_only)
        if editing and not read_only:
            layer.startEditing()


def editing_can_be_enabled(path: str, project: QgsProject | None = None) -> bool:
    """True when the clone may be written (stored ``can_write``) but its layers are still read-only.

    This is the case after a pull found write access that the clone did not
    have (e.g. an imported dataset was detached); the user is offered
    *Aktifkan edit* (``apply_write_access``).
    """
    if not open_clone(path).can_write:
        return False
    return any(layer.readOnly() for layer in project_clone_layers(path, project))


def remove_clone_from_project(path: str, project: QgsProject | None = None) -> None:
    """Remove the clone's layers (and its group when left empty) so QGIS releases the file."""
    project = project or QgsProject.instance()
    group = clone_group(path, project)
    project.removeMapLayers([layer.id() for layer in project_clone_layers(path, project)])
    if group is not None and not group.children() and group.parent() is not None:
        group.parent().removeChildNode(group)
