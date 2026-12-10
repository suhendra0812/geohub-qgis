"""Headless check of push, pull, conflict resolution and re-clone (Task 8).

Runs under QGIS Python against a running GeoHub stack, with a throwaway QGIS
profile and auth DB. It creates its own fixture dataset with the owner key
(title starting with ``geohub_``, a property named ``GEOM``), shares it with
*edit* permission with a second user under row policies (all rows readable,
only ``zona = A`` editable), and deletes it again at the end. The second
user's edits are made over REST, as "someone else" editing in GeoHub.

Environment:
  GEOHUB_URL                   portal base URL (default http://127.0.0.1:18080)
  GEOHUB_TEST_KEY              read/write API key of a user who may create datasets
  GEOHUB_TEST_OTHER_KEY        read/write API key of another member of the same organisation
  GEOHUB_TEST_READONLY_KEY     optional: a read-only API key of the GEOHUB_TEST_KEY user
  GEOHUB_TEST_IMPORTED_DATASET optional: id of an imported dataset (``config.import``) the
                               GEOHUB_TEST_KEY user manages. THE CHECK DETACHES IT.

Example (PowerShell):
  $env:QT_QPA_PLATFORM='offscreen'
  & C:\\OSGeo4W\\bin\\python-qgis.bat scripts\\headless_check_task8.py

Exits non-zero if any check fails. Keys are never printed.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

PROFILE = tempfile.mkdtemp(prefix="geohub-qgis-check-")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = PROFILE
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from qgis.core import (  # noqa: E402
    Qgis,
    QgsApplication,
    QgsFeedback,
    QgsFieldConstraints,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
    QgsVectorLayerUtils,
)

FAILURES: list[str] = []


def check(cond: bool, label: str) -> None:
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        FAILURES.append(label)


def api(base: str, key: str, method: str, path: str, body=None):
    """Plain REST call for fixtures and server-side checks (outside the plugin client)."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Authorization", f"Bearer {key}")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req) as res:  # noqa: S310 - local test stack
        raw = res.read()
    return json.loads(raw) if raw else None


def pt(x, y):
    return {"type": "Point", "coordinates": [x, y]}


FIXTURE_FEATURES = [
    {"type": "Feature", "geometry": pt(107.10, -6.30), "properties": {"nama": "Satu", "zona": "A", "n": 1, "GEOM": "bentrok"}},
    {"type": "Feature", "geometry": pt(107.11, -6.31), "properties": {"nama": "Dua", "zona": "A", "n": 2}},
    {"type": "Feature", "geometry": pt(107.12, -6.32), "properties": {"nama": "Tiga", "zona": "B", "n": 3}},
    {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[107.1, -6.3], [107.2, -6.3], [107.2, -6.2], [107.1, -6.3]]]},
     "properties": {"nama": "Empat", "zona": "A", "n": 4}},
    {"type": "Feature", "geometry": pt(107.13, -6.33), "properties": {"nama": "Lima", "zona": "A", "n": 5}},
    {"type": "Feature", "geometry": pt(107.14, -6.34), "properties": {"nama": "Enam", "zona": "B", "n": 6}},
]  # fmt: skip

FIXTURE_SCHEMA = [
    {"name": "nama", "dataType": "text"},
    {"name": "zona", "dataType": "text"},
    {"name": "n", "dataType": "integer"},
]


def create_fixture(base: str, key: str, other_id: str) -> str:
    title = f"geohub_jalan {uuid.uuid4().hex[:8]}"
    fc = {"type": "FeatureCollection", "features": FIXTURE_FEATURES}
    ds = api(base, key, "POST", "/api/assets", {"title": title, "type": "dataset", "access": "private",
                                                "config": {"kind": "vector", "data": fc}})
    ds_id = ds["id"]
    api(base, key, "PUT", f"/api/assets/{ds_id}/schema", {"fields": FIXTURE_SCHEMA})
    api(base, key, "PUT", f"/api/assets/{ds_id}/shares",
        {"principal_type": "user", "principal_id": other_id, "permission": "edit"})
    api(base, key, "POST", f"/api/assets/{ds_id}/policies", {"name": "baca semua", "rule": {
        "principal": {"kind": "user", "id": other_id}, "editable": False}})
    api(base, key, "POST", f"/api/assets/{ds_id}/policies", {"name": "edit zona A", "rule": {
        "principal": {"kind": "user", "id": other_id}, "row_filter": {"op": "eq", "field": "zona", "value": "A"},
        "editable": True}})
    return ds_id


def server_state(base: str, key: str, ds_id: str) -> dict[str, dict]:
    """id -> latest pull change (version, deleted, feature) as the given key sees it."""
    out: dict[str, dict] = {}
    since = 0
    while True:
        page = api(base, key, "GET", f"/api/assets/{ds_id}/sync?since={since}&limit=5000")
        for change in page["changes"]:
            out[change["id"]] = change
        since = page["cursor"]
        if not page["has_more"]:
            return out


def other_push(base: str, key: str, ds_id: str, ops: list[dict]) -> list[dict]:
    return api(base, key, "POST", f"/api/assets/{ds_id}/sync", {"ops": ops})["results"]


def table(path: str, sql: str, args=()) -> list[tuple]:
    db = sqlite3.connect(path)
    try:
        return db.execute(sql, args).fetchall()
    finally:
        db.close()


def by_name(path: str) -> dict:
    from geohub_qgis.offline.clone import read_rows

    rows, _ = read_rows(path)
    return {r.attrs.get("nama"): r for r in rows}


def edit(path: str, layer_name: str, gid: str, values: dict) -> None:
    """Change attributes of one row through a QGIS layer and save, as a user would."""
    lyr = QgsVectorLayer(f"{path}|layername={layer_name}", "e", "ogr")
    fid = next(f.id() for f in lyr.getFeatures() if f["geohub_id"] == gid)
    lyr.startEditing()
    for name, value in values.items():
        lyr.changeAttributeValue(fid, lyr.fields().indexOf(name), value)
    assert lyr.commitChanges(), lyr.commitErrors()


class Recorder:
    """Client wrapper that records the ops it sends and can fail from the n-th push on."""

    def __init__(self, client, fail_from: int | None = None):
        self.client = client
        self.fail_from = fail_from
        self.sent: list[list[dict]] = []

    def push(self, asset_id, ops):
        from geohub_client import ApiError

        if self.fail_from is not None and len(self.sent) + 1 >= self.fail_from:
            raise ApiError(0, "jaringan terputus (simulasi)")
        self.sent.append(ops)
        return self.client.push(asset_id, ops)

    def __getattr__(self, name):
        return getattr(self.client, name)


def run(base: str, key: str, okey: str, rokey: str | None, imported: str | None, folder: str, cleanup: list) -> None:
    from geohub_qgis import settings as connection
    from geohub_qgis.edit import sync
    from geohub_qgis.edit.push import change_counts
    from geohub_qgis.network import make_client
    from geohub_qgis.offline import clone as clone_mod
    from geohub_qgis.ui.clone_dialog import clone_finished_messages
    from geohub_qgis.ui.conflict_dialog import ConflictDialog, conflict_table
    from geohub_qgis.ui.push_edits_dialog import PushResultDialog

    manager = QgsApplication.authManager()
    manager.setPasswordHelperEnabled(False)
    check(manager.setMasterPassword("headless-throwaway", True), "master password set on throwaway DB")
    authcfg = connection.create_auth_config("owner", key)
    ocfg = connection.create_auth_config("other", okey)
    owner = connection.Connection("owner", base, authcfg)
    other = connection.Connection("other", base, ocfg)
    connection.save_connection(owner)
    connection.save_connection(other)
    client, oclient = make_client(base, authcfg), make_client(base, ocfg)
    other_id = oclient.me()["id"]
    ds = create_fixture(base, key, other_id)
    cleanup.append(ds)
    print(f"fixture dataset {ds}")
    project = QgsProject.instance()

    # ================================================================ R4 fixes
    info = clone_mod.clone_dataset(client, owner, ds, folder, QgsFeedback())
    path = info.path
    meta = clone_mod.open_clone(path)
    check(meta.title.startswith("geohub_jalan"), f"title starts with geohub_ ({meta.title})")
    check(set(clone_mod.clone_layers(path)) == {"point", "polygon"}, f"(b) clone_layers finds geohub_* layers {clone_mod.clone_layers(path)}")
    check(info.dropped == ["GEOM"], f"(a) property GEOM dropped and reported {info.dropped}")
    point_layer, poly_layer = info.layers["point"], info.layers["polygon"]
    lyr = QgsVectorLayer(f"{path}|layername={point_layer}", "p", "ogr")
    check(lyr.isValid() and all(f.name().lower() != "geom" for f in lyr.fields()), "(a) no GEOM attribute column")
    rows, baselines = clone_mod.read_rows(path)
    check(len(rows) == 6 and sync.pending_changes(path) == ([], []), f"6 rows, nothing pending ({len(rows)})")
    iface = StubIface()
    clone_finished_messages(iface, info)
    check(any("GEOM" in t for k, t in iface.bar.messages if k == "warning"), "(a) dropped property reported in the message bar")
    project.removeAllMapLayers()
    project.layerTreeRoot().removeAllChildren()

    idx = lyr.fields().indexOf("geohub_id")
    cons = lyr.fields().at(idx).constraints()
    check(bool(cons.constraints() & QgsFieldConstraints.Constraint.ConstraintUnique), "(c) geohub_id has a unique constraint")
    check(lyr.fields().at(idx).splitPolicy() == Qgis.FieldDomainSplitPolicy.DefaultValue, "(c) geohub_id split policy = default value")
    existing = by_name(path)["Enam"].geohub_id
    pasted = QgsVectorLayerUtils.createFeature(lyr, QgsGeometry.fromWkt("MultiPoint ((107.5 -6.5))"), {idx: existing})
    new_id = str(pasted["geohub_id"])
    check(new_id != existing and bool(uuid.UUID(new_id)), "(c) pasted feature with a used geohub_id gets a new UUID")
    lyr.startEditing()
    lyr.addFeature(pasted)
    check(lyr.commitChanges(), "(c) pasted feature saves (no unique index violation)")
    lyr.startEditing()
    lyr.deleteFeature(next(f.id() for f in lyr.getFeatures() if f["geohub_id"] == new_id))
    check(lyr.commitChanges(), "pasted feature removed again")
    del lyr

    # ================================================================ push create/update/delete
    names = by_name(path)
    satu, dua, empat = names["Satu"].geohub_id, names["Dua"].geohub_id, names["Empat"].geohub_id
    tiga, lima = names["Tiga"].geohub_id, names["Lima"].geohub_id
    v0 = {g: b.version for g, b in clone_mod.read_rows(path)[1].items()}
    lyr = QgsVectorLayer(f"{path}|layername={point_layer}", "p", "ogr")
    f = lyr.fields()
    lyr.startEditing()
    lyr.changeAttributeValue(next(x.id() for x in lyr.getFeatures() if x["geohub_id"] == satu), f.indexOf("nama"), "Satu diubah")
    lyr.deleteFeature(next(x.id() for x in lyr.getFeatures() if x["geohub_id"] == dua))
    new = QgsVectorLayerUtils.createFeature(lyr, QgsGeometry.fromWkt("MultiPoint ((107.3 -6.4))"),
                                            {f.indexOf("nama"): "Baru", f.indexOf("zona"): "A", f.indexOf("n"): 9})
    lyr.addFeature(new)
    check(lyr.commitChanges(), "create/update/delete saved through QGIS")
    baru = str(new["geohub_id"])
    del lyr
    changes, held = sync.pending_changes(path)
    check(change_counts(changes) == {"create": 1, "update": 1, "delete": 1} and held == [],
          f"summary counts {change_counts(changes)}")
    result = sync.push_clone(path, client, QgsFeedback())
    check(len(result.accepted) == 3 and not result.conflicts and not result.rejected and result.error is None,
          f"push accepted 3 ({result.accepted}, {result.conflicts}, {result.rejected}, {result.error})")
    srv = server_state(base, key, ds)
    check(srv[satu]["version"] == v0[satu] + 1 and srv[satu]["feature"]["properties"]["nama"] == "Satu diubah",
          "server: update visible, version bumped")
    check(srv[satu]["feature"]["properties"].get("GEOM") == "bentrok", "server: property not in the clone kept (merge)")
    check(srv[dua]["deleted"], "server: delete visible")
    check(baru in srv and srv[baru]["version"] == 1 and srv[baru]["feature"]["geometry"]["type"] == "Point"
          and srv[baru]["feature"]["properties"] == {"nama": "Baru", "zona": "A", "n": 9},
          "server: create visible (single Point restored)")
    hist = api(base, key, "GET", f"/api/assets/{ds}/features/{satu}/history")
    check(len(hist["versions"]) >= 2 and hist["versions"][0]["version"] == srv[satu]["version"],
          f"history entries for the update ({[v['version'] for v in hist['versions']]})")
    hist = api(base, key, "GET", f"/api/assets/{ds}/features/{baru}/history")
    check(len(hist["versions"]) >= 1, "history entry for the create")
    _, base1 = clone_mod.read_rows(path)
    check(base1[satu].version == srv[satu]["version"] and base1[baru].version == 1 and dua not in base1,
          "local baselines follow the accepted results")
    col = dict(table(path, f'SELECT geohub_id, geohub_version FROM "{point_layer}"'))
    check(col[satu] == srv[satu]["version"] and col[baru] == 1, "geohub_version column updated")
    check(table(path, f'SELECT geohub_geomtype FROM "{point_layer}" WHERE geohub_id = ?', (baru,)) == [("Point",)],
          "new row gets geohub_geomtype from the pushed geometry")
    check(sync.pending_changes(path) == ([], []), "nothing pending after push")
    again = sync.push_clone(path, client, QgsFeedback())
    check(again.total == 0 and again.sent == 0, "second push sends nothing")

    # ================================================================ push conflict, keep server
    vs = srv[satu]["version"]
    r = other_push(base, okey, ds, [{"op": "upsert", "id": satu, "base_version": vs, "properties": {"nama": "Satu oleh lain"}}])
    check(r[0]["status"] == "ok", f"other user edits Satu over REST ({r[0]['status']})")
    edit(path, point_layer, satu, {"n": 42})
    result = sync.push_clone(path, client, QgsFeedback())
    check([g for g, _ in result.conflicts] == [satu] and not result.accepted, f"push reports a conflict ({result.conflicts})")
    stored = table(path, "SELECT geohub_id, source, server FROM geohub_conflicts")
    check(len(stored) == 1 and stored[0][:2] == (satu, "push") and json.loads(stored[0][2])["version"] == vs + 1,
          "conflict stored locally (source push, server copy)")
    server_conflicts = api(base, key, "GET", f"/api/assets/{ds}/conflicts")
    check(any(c["feature_id"] == satu and c["resolved_at"] is None for c in server_conflicts),
          "conflict stored on the server (GET /conflicts)")
    held_push = sync.push_clone(path, client, QgsFeedback())
    check(held_push.total == 0 and held_push.skipped == [satu], "row with an open conflict is held back from the next push")
    check(len(api(base, key, "GET", f"/api/assets/{ds}/conflicts")) == len(server_conflicts), "no duplicate server conflict")
    items = sync.list_conflicts(path)
    check(len(items) == 1 and items[0].mine.attrs["n"] == 42 and items[0].server["properties"]["nama"] == "Satu oleh lain",
          "list_conflicts gives mine and server copies")
    dialog = ConflictDialog(StubIface(), path)
    table_rows = conflict_table(items[0])
    check(dialog.list.count() == 1 and dialog.table.rowCount() == len(table_rows) and dialog.server_button.isEnabled(),
          "conflict dialog lists the conflict")
    check(("n", "42", "1") in table_rows and ("nama", "Satu diubah", "Satu oleh lain") in table_rows,
          f"conflict dialog: mine vs server side by side {table_rows}")
    del dialog
    sync.resolve_conflict(path, satu, "server")
    row = by_name(path)["Satu oleh lain"]
    _, b = clone_mod.read_rows(path)
    check(row.attrs["n"] == 1 and b[satu].version == vs + 1, "keep server: row and baseline = server copy")
    check(sync.pending_changes(path) == ([], []) and sync.conflict_rows(path) == {}, "keep server: nothing pending, conflict removed")

    # ================================================================ push conflict, keep mine
    ve = server_state(base, key, ds)[empat]["version"]
    r = other_push(base, okey, ds, [{"op": "upsert", "id": empat, "base_version": ve, "properties": {"nama": "Empat lain"}}])
    check(r[0]["status"] == "ok", "other user edits Empat")
    edit(path, poly_layer, empat, {"n": 7})
    result = sync.push_clone(path, client, QgsFeedback())
    check([g for g, _ in result.conflicts] == [empat], "push conflict on Empat")
    sync.resolve_conflict(path, empat, "mine")
    _, b = clone_mod.read_rows(path)
    changes, _ = sync.pending_changes(path)
    check(b[empat].version == ve + 1 and by_name(path)["Empat"].attrs["n"] == 7, "keep mine: baseline at server version, row unchanged")
    check(len(changes) == 1 and changes[0].kind == "update" and changes[0].base_version == ve + 1
          and changes[0].changed_props == {"nama": "Empat", "n": 7}, f"keep mine: row pending against the server copy {changes}")
    check(sync.conflict_rows(path) == {}, "keep mine: conflict removed")
    result = sync.push_clone(path, client, QgsFeedback())
    srv = server_state(base, key, ds)
    check([g for g, _ in result.accepted] == [empat] and not result.conflicts, "keep mine: next push accepted (no conflict)")
    check(srv[empat]["feature"]["properties"]["nama"] == "Empat" and srv[empat]["feature"]["properties"]["n"] == 7,
          "keep mine: server now equals the local row")

    # ================================================================ keep mine keeps server-only properties
    vs1 = srv[satu]["version"]
    r = other_push(base, okey, ds, [{"op": "upsert", "id": satu, "base_version": vs1, "properties": {"nama": "Satu lain"}}])
    check(r[0]["status"] == "ok", "other user edits Satu again")
    edit(path, point_layer, satu, {"n": 43})
    result = sync.push_clone(path, client, QgsFeedback())
    check([g for g, _ in result.conflicts] == [satu], "push conflict on Satu (server has GEOM, the clone has no column)")
    item = next(i for i in sync.list_conflicts(path) if i.geohub_id == satu)
    check(("GEOM", "(tidak ada di clone)", "bentrok") in conflict_table(item),
          "conflict dialog marks a server-only property as not in the clone")
    sync.resolve_conflict(path, satu, "mine")
    changes, _ = sync.pending_changes(path)
    check(len(changes) == 1 and changes[0].changed_props == {"nama": "Satu oleh lain", "n": 43},
          f"keep mine: GEOM not pending ({changes[0].changed_props if changes else None})")
    result = sync.push_clone(path, client, QgsFeedback())
    srv = server_state(base, key, ds)
    props = srv[satu]["feature"]["properties"]
    check([g for g, _ in result.accepted] == [satu] and props.get("GEOM") == "bentrok"
          and props.get("nama") == "Satu oleh lain" and props.get("n") == 43,
          f"keep mine: server-only GEOM kept, clone fields overwritten ({props})")
    edit(path, point_layer, satu, {"n": 1})
    result = sync.push_clone(path, client, QgsFeedback())
    srv = server_state(base, key, ds)
    check([g for g, _ in result.accepted] == [satu] and srv[satu]["feature"]["properties"]["n"] == 1, "Satu n back to 1")

    # ================================================================ pull
    project_layers = clone_mod.add_clone_to_project(path, project)
    check(len(project_layers) == 2, "clone added to the project")
    vt = srv[tiga]["version"]
    v_satu, v_empat, v_lima = srv[satu]["version"], srv[empat]["version"], srv[lima]["version"]
    line_id = str(uuid.uuid4())
    r = other_push(base, okey, ds, [
        {"op": "upsert", "id": satu, "base_version": v_satu, "properties": {"n": 100}},
        {"op": "upsert", "id": empat, "base_version": v_empat, "properties": {"n": 400}},
        {"op": "delete", "id": lima, "base_version": v_lima},
        {"op": "upsert", "id": line_id, "geometry": {"type": "LineString", "coordinates": [[107.1, -6.1], [107.2, -6.2]]},
         "properties": {"nama": "Garis lain", "zona": "A", "n": 8}},
    ])
    check([x["status"] for x in r] == ["ok"] * 4, f"other user: update, update, delete, create ({[x['status'] for x in r]})")
    edit(path, poly_layer, empat, {"n": 44})  # pending, and changed on the server: conflict
    edit(path, point_layer, tiga, {"n": 33})  # pending, untouched on the server
    cursor_before = clone_mod.open_clone(path).cursor
    pulled = sync.pull_clone(path, client, QgsFeedback())
    names = by_name(path)
    check(names["Satu oleh lain"].attrs["n"] == 100 and lima not in {r.geohub_id for r in clone_mod.read_rows(path)[0]},
          "pull brings the other user's update and delete")
    check("Garis lain" in names and any(n.endswith("_garis") for n in pulled.new_layers), f"pull brings a new line feature into a new layer {pulled.new_layers}")
    check(names["Tiga"].attrs["n"] == 33 and names["Empat"].attrs["n"] == 44, "pending local edits untouched by pull")
    check([c.id for c in pulled.conflicts] == [empat], f"pull conflict on Empat ({[c.id for c in pulled.conflicts]})")
    stored = dict((g, (s, json.loads(srv_))) for g, s, srv_ in table(path, "SELECT geohub_id, source, server FROM geohub_conflicts"))
    check(stored.get(empat, ("", {}))[0] == "pull" and stored[empat][1]["properties"]["n"] == 400, "pull conflict stored (source pull)")
    check(clone_mod.open_clone(path).cursor > cursor_before, "cursor advanced")
    added = sync.add_new_layers(path, pulled.new_layers, project)
    group = sync.clone_group(path, project)
    check(len(added) == 1 and group is not None and len(group.findLayers()) == 3, "new family layer added to the clone's group")
    check(all(not lyr_.readOnly() for lyr_ in added), "new layer editable for a writable clone")
    changes, held = sync.pending_changes(path)
    check({c.geohub_id for c in changes} == {tiga} and held == [empat], "pending: Tiga sent, Empat held by the conflict")
    sync.resolve_conflict(path, empat, "mine")
    result = sync.push_clone(path, client, QgsFeedback())
    srv = server_state(base, key, ds)
    check({g for g, _ in result.accepted} == {tiga, empat}, f"push after pull accepted ({result.accepted})")
    check(srv[tiga]["feature"]["properties"]["n"] == 33 and srv[tiga]["version"] == vt + 1, "server got Tiga's edit")
    again = sync.pull_clone(path, client, QgsFeedback())
    check(not again.conflicts and sync.pending_changes(path) == ([], []), "pull after push: no conflicts, nothing pending")

    # ================================================================ edit saved while a pull runs
    line_layer = next(n for n in pulled.new_layers if n.endswith("_garis"))
    srv = server_state(base, key, ds)
    r = other_push(base, okey, ds, [
        {"op": "upsert", "id": satu, "base_version": srv[satu]["version"], "properties": {"n": 500}},
        {"op": "delete", "id": line_id, "base_version": srv[line_id]["version"]},
        {"op": "upsert", "id": empat, "base_version": srv[empat]["version"], "properties": {"n": 501}},
    ])
    check([x["status"] for x in r] == ["ok"] * 3, "other user: update Satu and Empat, delete the line")
    real_read_rows = sync.read_rows
    hooked: list[str] = []

    def read_then_edit(p):
        out = real_read_rows(p)
        if not hooked:  # the user saves edits after the pull read the rows, before it writes
            hooked.append(p)
            edit(path, point_layer, satu, {"nama": "Satu saat ambil"})
            edit(path, line_layer, line_id, {"n": 88})
        return out

    poly_project = next(lyr_ for lyr_ in sync.project_clone_layers(path, project) if poly_layer in lyr_.source())
    poly_project.startEditing()  # an open edit session without unsaved edits, as after "Simpan edit sekarang?"
    sync.read_rows = read_then_edit
    try:
        raced = sync.pull_clone(path, client, QgsFeedback())
    finally:
        sync.read_rows = real_read_rows
    names = by_name(path)
    check(bool(hooked) and sorted(c.id for c in raced.conflicts) == sorted([satu, line_id]),
          f"edits saved during the pull become pull conflicts ({[c.id for c in raced.conflicts]})")
    check("Satu saat ambil" in names and names["Satu saat ambil"].attrs["n"] == 100, "Satu: local edit not overwritten")
    check(names.get("Garis lain") is not None and names["Garis lain"].attrs["n"] == 88, "line: edited row not deleted")
    check(names["Empat"].attrs["n"] == 501 and empat in {c.id for c in raced.upsert}, "untouched row still pulled")
    stored = {g: s_ for g, s_, _ in table(path, "SELECT geohub_id, source, server FROM geohub_conflicts")}
    check(stored == {satu: "pull", line_id: "pull"}, f"late conflicts stored with source pull ({stored})")
    _, b = clone_mod.read_rows(path)
    check(b[satu].version == srv[satu]["version"] and b[empat].version == srv[empat]["version"] + 1,
          "baseline of the edited row not reset to the server copy")
    changes, held = sync.pending_changes(path)
    check(not changes and held == sorted([satu, line_id]), f"both edits pending, held by their conflicts ({held})")
    sync.reload_clone_layers(path, project)
    shown = {f_["geohub_id"]: f_["n"] for f_ in poly_project.getFeatures()}
    check(poly_project.isEditable() and shown.get(empat) == 501,
          f"editable layer reloaded after the pull, still in edit mode ({shown.get(empat)})")
    poly_project.rollBack()
    sync.resolve_conflict(path, satu, "server")
    sync.resolve_conflict(path, line_id, "server")
    names = by_name(path)
    check(names["Satu oleh lain"].attrs["n"] == 500 and "Garis lain" not in names
          and sync.pending_changes(path) == ([], []), "late conflicts resolved with the server copy")
    srv = server_state(base, key, ds)

    # ================================================================ re-clone carries pending edits
    vs_now = srv[satu]["version"]
    edit(path, point_layer, satu, {"n": 101})                        # will conflict: server moves below
    edit(path, point_layer, tiga, {"nama": "Tiga lokal"})            # plain pending update
    lyr = QgsVectorLayer(f"{path}|layername={point_layer}", "p", "ogr")
    f = lyr.fields()
    lyr.startEditing()
    lyr.deleteFeature(next(x.id() for x in lyr.getFeatures() if x["geohub_id"] == baru))
    created = QgsVectorLayerUtils.createFeature(lyr, QgsGeometry.fromWkt("MultiPoint ((107.6 -6.6))"),
                                                {f.indexOf("nama"): "Baru lagi", f.indexOf("zona"): "A"})
    lyr.addFeature(created)
    check(lyr.commitChanges(), "pending edits saved before re-clone")
    created_id = str(created["geohub_id"])
    del lyr
    r = other_push(base, okey, ds, [{"op": "upsert", "id": satu, "base_version": vs_now, "properties": {"nama": "Satu lagi"}}])
    check(r[0]["status"] == "ok", "other user edits Satu before the re-clone")
    before = {c.geohub_id: c.kind for c in sync.pending_changes(path)[0]}
    sync.remove_clone_from_project(path, project)
    check(sync.project_clone_layers(path, project) == [] and sync.clone_group(path, project) is None, "clone layers removed from the project")
    rinfo = sync.reclone(path, client, QgsFeedback())
    check(rinfo.path == path and os.path.isfile(path) and not os.path.exists(path + ".bak"), "re-clone replaced the file, no .bak left")
    check(not any(n.startswith(".geohub-reclone-") for n in os.listdir(folder)), "re-clone work folder removed")
    after = {c.geohub_id: c.kind for c in sync.pending_changes(path)[0]}
    check(after == before == {satu: "update", tiga: "update", baru: "delete", created_id: "create"},
          f"pending edits carried over by geohub_id ({after})")
    names = by_name(path)
    check(names["Satu lagi"].attrs["n"] == 101, "carried update applied on top of the server's newer row")
    check("Tiga lokal" in names and "Baru lagi" in names and baru not in {r.geohub_id for r in clone_mod.read_rows(path)[0]},
          "carried update/create/delete present in the new file")
    result = sync.push_clone(path, client, QgsFeedback())
    check({g for g, _ in result.accepted} == {tiga, baru, created_id} and [g for g, _ in result.conflicts] == [satu],
          f"after re-clone: edits pushed, the stale one conflicts ({result.accepted}, {[g for g, _ in result.conflicts]})")
    sync.resolve_conflict(path, satu, "server")
    check(sync.pending_changes(path) == ([], []), "nothing pending after resolving")
    readd = clone_mod.add_clone_to_project(path, project)
    check(len(readd) == len(clone_mod.clone_layers(path)) == 2, "re-cloned layers added back (the line was deleted)")
    sync.remove_clone_from_project(path, project)

    # ================================================================ interrupted push (> 1000 ops)
    many = [{"id": str(uuid.uuid4()), "geometry": pt(107.0 + i / 10000, -6.0),
             "properties": {"nama": f"Massal {i}", "zona": "A", "n": i}} for i in range(1500)]
    clone_mod.write_rows(path, many, [], {}, baselines=False)
    changes, _ = sync.pending_changes(path)
    check(change_counts(changes)["create"] == 1500, "1500 pending creates")
    failing = Recorder(client, fail_from=2)
    result = sync.push_clone(path, failing, QgsFeedback())
    first_ids = {op["id"] for op in failing.sent[0]}
    check(result.sent == 1000 and len(result.accepted) == 1000 and result.error and "terputus" in result.error,
          f"push stopped after the first batch ({result.sent}, {len(result.accepted)}, {result.error})")
    changes, _ = sync.pending_changes(path)
    check(len(changes) == 500 and not first_ids & {c.geohub_id for c in changes}, "500 still pending, none of the accepted")
    recorder = Recorder(client)
    result = sync.push_clone(path, recorder, QgsFeedback())
    resent = [op for batch in recorder.sent for op in batch]
    check(len(resent) == 500 and not first_ids & {op["id"] for op in resent} and all("base_version" not in op for op in resent),
          "re-push sends only the remaining 500 creates")
    check(len(result.accepted) == 500 and result.error is None, "re-push accepted")
    srv = server_state(base, key, ds)
    live_massal = [c for c in srv.values() if not c["deleted"] and c["feature"]["properties"].get("nama", "").startswith("Massal")]
    check(len(live_massal) == 1500 and all(srv[op["id"]]["version"] == 1 for op in failing.sent[0]),
          "server has each bulk row once, accepted rows never re-created")
    check(sync.pending_changes(path) == ([], []), "nothing pending after the resumed push")

    # ================================================================ denied rows (other user's clone)
    oinfo = clone_mod.clone_dataset(oclient, other, ds, folder, QgsFeedback())
    opath = oinfo.path
    check(clone_mod.open_clone(opath).can_write, "other user's clone is writable (zona A rows)")
    o_tiga, o_satu = tiga, satu  # same geohub_ids in every clone
    edit(opath, oinfo.layers["point"], o_tiga, {"n": 333})  # zona B: not editable
    edit(opath, oinfo.layers["point"], o_satu, {"n": 111})  # zona A: editable
    result = sync.push_clone(opath, oclient, QgsFeedback())
    check([g for g, _ in result.accepted] == [o_satu] and [(g, s) for g, s, _ in result.rejected] == [(o_tiga, "denied")],
          f"out-of-scope row denied, in-scope accepted ({result.accepted}, {result.rejected})")
    check({c.geohub_id for c in sync.pending_changes(opath)[0]} == {o_tiga}, "denied row stays pending")
    dialog = PushResultDialog(StubIface(), opath, result)
    check(dialog.denied == [o_tiga] and dialog.remove_button.text() == "Hapus dari salinan lokal",
          "result dialog offers Hapus dari salinan lokal for denied rows")
    del dialog
    sync.remove_local(opath, [o_tiga])
    orows, obase = clone_mod.read_rows(opath)
    check(o_tiga not in {r.geohub_id for r in orows} and o_tiga not in obase and sync.pending_changes(opath) == ([], []),
          "Hapus dari salinan lokal: row and baseline gone, nothing pending")
    props = server_state(base, key, ds)[o_tiga]["feature"]["properties"]
    check(props["n"] == 33 and props["nama"] == "Tiga lokal", "server row unchanged by the denial")

    # ================================================================ read-only key
    if rokey:
        rcfg = connection.create_auth_config("readonly", rokey)
        roconn = connection.Connection("readonly", base, rcfg)
        roclient = make_client(base, rcfg)
        # A dataset without row policies: a read-only key is capped to *view*,
        # so on the fixture (which has policies) the owner would see no rows.
        ro_ds = api(base, key, "POST", "/api/assets", {
            "title": f"RO check {uuid.uuid4().hex[:8]}", "type": "dataset", "access": "private",
            "config": {"kind": "vector", "data": {"type": "FeatureCollection", "features": FIXTURE_FEATURES[:1]}}})["id"]
        cleanup.append(ro_ds)
        api(base, key, "PUT", f"/api/assets/{ro_ds}/schema", {"fields": FIXTURE_SCHEMA})
        rinfo = clone_mod.clone_dataset(roclient, roconn, ro_ds, folder, QgsFeedback())
        check(not clone_mod.open_clone(rinfo.path).can_write, "read-only key: clone can_write false")
        edit(rinfo.path, rinfo.layers["point"], clone_mod.read_rows(rinfo.path)[0][0].geohub_id, {"n": 66})
        result = sync.push_clone(rinfo.path, roclient, QgsFeedback())
        print(f"     read-only push message: {result.error}")
        check(bool(result.error) and result.error.startswith("403") and not result.accepted, "read-only key: push refused with the server message")
        check(len(sync.pending_changes(rinfo.path)[0]) == 1, "read-only key: edit stays pending")
    else:
        print("SKIP read-only key (GEOHUB_TEST_READONLY_KEY not set)")

    # ================================================================ imported -> detach -> Aktifkan edit
    if imported:
        iinfo = clone_mod.clone_dataset(client, owner, imported, folder, QgsFeedback())
        ipath = iinfo.path
        imeta = clone_mod.open_clone(ipath)
        check(imeta.imported and not imeta.can_write, "imported clone read-only")
        ilayers = clone_mod.add_clone_to_project(ipath, project)
        check(all(x.readOnly() for x in ilayers), "imported clone layers read-only in the project")
        gid = clone_mod.read_rows(ipath)[0][0].geohub_id
        db_edit_layer = iinfo.layers["point"]
        sync.remove_clone_from_project(ipath, project)
        # Without a schema every property is a read-only column: move the point instead.
        moved = QgsVectorLayer(f"{ipath}|layername={db_edit_layer}", "i", "ogr")
        moved.startEditing()
        moved.changeGeometry(next(x.id() for x in moved.getFeatures() if x["geohub_id"] == gid),
                             QgsGeometry.fromWkt("MultiPoint ((107.9 -6.9))"))
        check(moved.commitChanges() and len(sync.pending_changes(ipath)[0]) == 1, "imported clone: geometry edit pending")
        del moved
        result = sync.push_clone(ipath, client, QgsFeedback())
        print(f"     imported push message: {result.error}")
        check(bool(result.error) and result.error.startswith("409") and "imported" in result.error, "imported: push refused with the server message")
        ilayers = clone_mod.add_clone_to_project(ipath, project)
        check(not sync.editing_can_be_enabled(ipath, project), "no Aktifkan edit offer before detach")
        api(base, key, "POST", f"/api/assets/{imported}/import/detach")
        pulled = sync.pull_clone(ipath, client, QgsFeedback())
        check(not pulled.can_write_before and pulled.can_write, "pull after detach: can_write false -> true")
        check(clone_mod.open_clone(ipath).can_write and not clone_mod.open_clone(ipath).imported, "meta can_write true, imported false")
        check(sync.editing_can_be_enabled(ipath, project), "Aktifkan edit offered")
        sync.apply_write_access(ipath, project)
        group = sync.clone_group(ipath, project)
        check(all(not x.readOnly() for x in sync.project_clone_layers(ipath, project)) and group.name() == imeta.title,
              f"Aktifkan edit: layers editable, group renamed ({group.name()})")
        check(not sync.editing_can_be_enabled(ipath, project), "no further offer")
        result = sync.push_clone(ipath, client, QgsFeedback())
        check(len(result.accepted) == 1 and result.error is None, "pending edit pushed after detach")
        geom = server_state(base, key, imported)[gid]["feature"]["geometry"]
        check(geom == {"type": "Point", "coordinates": [107.9, -6.9]}, f"server has the moved point {geom}")
        sync.remove_clone_from_project(ipath, project)
    else:
        print("SKIP imported dataset (GEOHUB_TEST_IMPORTED_DATASET not set)")

    # task wrapper: errors reach on_done, results too
    outcome: list = []
    task = sync.SyncTask("x", lambda fb: 1 / 0, lambda res, err: outcome.append((res, err)))
    task.finished(task.run())
    check(outcome and outcome[0][0] is None and isinstance(outcome[0][1], ZeroDivisionError), "SyncTask reports errors")

    # a second sync action on a clone with a running task is refused
    from geohub_qgis.ui import common as dialogs

    busy = sync.SyncTask("y", lambda fb: None, lambda res, err: None)
    busy.clone_path = os.path.normcase(os.path.abspath(path))
    dialogs._sync_tasks.add(busy)
    stub = StubIface()
    check(dialogs.is_busy(stub, path) and not dialogs.is_busy(stub, opath), "sync action refused while the clone is busy")
    check(any("masih berjalan" in t for k, t in stub.bar.messages if k == "warning"), "busy warning shown")
    dialogs._sync_tasks.discard(busy)
    check(not dialogs.is_busy(stub, path), "not busy once the task is gone")


class StubBar:
    def __init__(self):
        self.messages: list[tuple[str, str]] = []

    def pushSuccess(self, title, text):  # noqa: N802
        self.messages.append(("success", text))

    def pushWarning(self, title, text):  # noqa: N802
        self.messages.append(("warning", text))

    def pushInfo(self, title, text):  # noqa: N802
        self.messages.append(("info", text))

    def pushCritical(self, title, text):  # noqa: N802
        self.messages.append(("critical", text))


class StubIface:
    def __init__(self):
        self.bar = StubBar()

    def messageBar(self):  # noqa: N802
        return self.bar


def check_wiring() -> None:
    """initGui builds the *GeoHub* menu and the clone layer context menu entries."""
    from qgis.PyQt.QtCore import QObject, pyqtSignal
    from qgis.PyQt.QtWidgets import QMainWindow, QMenu

    import geohub_qgis

    class Iface(QObject):
        currentLayerChanged = pyqtSignal(object)

        def __init__(self):
            super().__init__()
            self.window = QMainWindow()
            self.plugins = QMenu("Plugins", self.window)
            self.type_actions: list = []
            self.layer_actions: list = []
            self.active = None
            self.bar = StubBar()

        def mainWindow(self):  # noqa: N802
            return self.window

        def pluginMenu(self):  # noqa: N802
            return self.plugins

        def messageBar(self):  # noqa: N802
            return self.bar

        def activeLayer(self):  # noqa: N802
            return self.active

        def addCustomActionForLayerType(self, action, menu, layer_type, all_layers):  # noqa: N802
            self.type_actions.append((action.text(), menu, layer_type, all_layers))

        def addCustomActionForLayer(self, action, layer):  # noqa: N802
            self.layer_actions.append((action.text(), layer.id()))

        def removeCustomActionForLayerType(self, action):  # noqa: N802
            self.type_actions = [a for a in self.type_actions if a[0] != action.text()]
            return True

    iface = Iface()
    plugin = geohub_qgis.classFactory(iface)
    plugin.initGui()
    menu = iface.plugins.actions()[0].menu()
    labels = [a.text() for a in menu.actions() if not a.isSeparator()]
    check(labels == ["Hubungkan…", "Kirim edit", "Ambil terbaru", "Konflik…", "Clone ulang", "Tentang"], f"menu {labels}")
    check([t[0] for t in iface.type_actions] == ["Kirim edit", "Ambil terbaru", "Konflik…", "Clone ulang"]
          and all(not t[3] for t in iface.type_actions), "sync actions registered for clone layers only")
    check(not plugin.push_action.isEnabled(), "Kirim edit disabled without a clone")
    plugin._on_clone(lambda *_: None)
    check(any("Pilih" in t for _, t in iface.bar.messages), "sync action without a clone warns")
    plugin.unload()
    check(iface.type_actions == [], "unload removes the context menu actions")


def check_wiring_with_clone(folder: str) -> None:
    """Kirim edit follows the clone's can_write; clone layers get the context menu actions."""
    from qgis.PyQt.QtCore import QObject, pyqtSignal
    from qgis.PyQt.QtWidgets import QMainWindow, QMenu

    import geohub_qgis
    from geohub_qgis.offline import clone as clone_mod

    paths = [os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".gpkg")]
    writable = next((p for p in paths if clone_mod.open_clone(p).can_write), None)
    readonly = next((p for p in paths if not clone_mod.open_clone(p).can_write), None)
    if not writable or not readonly:
        print("SKIP wiring with clones (need a writable and a read-only clone)")
        return

    class Iface(QObject):
        currentLayerChanged = pyqtSignal(object)

        def __init__(self):
            super().__init__()
            self.window = QMainWindow()
            self.plugins = QMenu("Plugins", self.window)
            self.layer_actions: list = []
            self.active = None

        def mainWindow(self):  # noqa: N802
            return self.window

        def pluginMenu(self):  # noqa: N802
            return self.plugins

        def activeLayer(self):  # noqa: N802
            return self.active

        def addCustomActionForLayerType(self, *args):  # noqa: N802
            pass

        def addCustomActionForLayer(self, action, layer):  # noqa: N802
            self.layer_actions.append((action.text(), layer.id()))

        def removeCustomActionForLayerType(self, action):  # noqa: N802
            return True

    iface = Iface()
    plugin = geohub_qgis.classFactory(iface)
    plugin.initGui()
    project = QgsProject.instance()
    wl = clone_mod.add_clone_to_project(writable, project)
    rl = clone_mod.add_clone_to_project(readonly, project)
    check({lid for _, lid in iface.layer_actions} == {x.id() for x in wl + rl}, "context menu actions added to clone layers")
    iface.active = wl[0]
    iface.currentLayerChanged.emit(wl[0])
    check(plugin.push_action.isEnabled() and plugin.pull_action.isEnabled(), "writable clone: Kirim edit enabled")
    iface.active = rl[0]
    iface.currentLayerChanged.emit(rl[0])
    check(not plugin.push_action.isEnabled() and plugin.pull_action.isEnabled(), "read-only clone: Kirim edit disabled")
    plugin.unload()
    project.removeAllMapLayers()


def main() -> int:
    base = os.environ.get("GEOHUB_URL", "http://127.0.0.1:18080").rstrip("/")
    key = os.environ.get("GEOHUB_TEST_KEY", "")
    okey = os.environ.get("GEOHUB_TEST_OTHER_KEY", "")
    if not key or not okey:
        print("GEOHUB_TEST_KEY and GEOHUB_TEST_OTHER_KEY are required", file=sys.stderr)
        return 2
    app = QgsApplication([], True, PROFILE)
    app.initQgis()
    print(f"QGIS {Qgis.version()} | profile {PROFILE}")
    folder = os.path.join(PROFILE, "clones")
    cleanup: list[str] = []
    try:
        run(base, key, okey, os.environ.get("GEOHUB_TEST_READONLY_KEY") or None,
            os.environ.get("GEOHUB_TEST_IMPORTED_DATASET") or None, folder, cleanup)
        check_wiring()
        check_wiring_with_clone(folder)
    except Exception as exc:  # noqa: BLE001 - report and fail
        import traceback

        traceback.print_exc()
        FAILURES.append(f"exception: {exc!r}")
    finally:
        for ds_id in cleanup:
            try:
                api(base, key, "DELETE", f"/api/assets/{ds_id}")
            except (urllib.error.URLError, OSError) as exc:
                print(f"cleanup of {ds_id} failed: {exc}")
        QgsProject.instance().clear()
        app.exitQgis()
        shutil.rmtree(PROFILE, ignore_errors=True)
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nALL CHECKS PASSED")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
