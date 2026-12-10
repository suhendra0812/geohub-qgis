"""Headless check of cloning a GeoHub dataset to a GeoPackage (Task 7).

Runs under QGIS Python against a running GeoHub stack, with a throwaway QGIS
profile and auth DB. It creates its own fixture dataset with the owner key
(points + polygons + a null geometry + one GeometryCollection, a schema with a
coded domain, a range and a required field, an unregistered property), shares
it read-only with the restricted user under a policy that hides one field, and
deletes it again at the end.

Environment:
  GEOHUB_URL                   portal base URL (default http://127.0.0.1:18080)
  GEOHUB_TEST_KEY              read/write API key of a user who may create datasets
  GEOHUB_TEST_RESTRICTED_KEY   API key of another member of the same organisation
  GEOHUB_TEST_IMPORTED_DATASET optional: id of an imported dataset (``config.import``)
                               readable with GEOHUB_TEST_KEY

Example (PowerShell):
  $env:QT_QPA_PLATFORM='offscreen'
  & C:\\OSGeo4W\\bin\\python-qgis.bat scripts\\headless_check_task7.py

Exits non-zero if any check fails. Keys are never printed.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import urllib.request
import uuid
from pathlib import Path

PROFILE = tempfile.mkdtemp(prefix="geohub-qgis-check-")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = PROFILE
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from qgis.core import Qgis, QgsApplication, QgsFeedback, QgsProject, QgsVectorLayerUtils  # noqa: E402

FAILURES: list[str] = []


def check(cond: bool, label: str) -> None:
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        FAILURES.append(label)


def api(base: str, key: str, method: str, path: str, body=None):
    """Plain REST call for fixtures (outside the plugin client)."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Authorization", f"Bearer {key}")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req) as res:  # noqa: S310 - local test stack
        raw = res.read()
    return json.loads(raw) if raw else None


FIXTURE_FEATURES = [
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [107.15, -6.30]},
     "properties": {"nama": "Pos A", "status": 1, "luas": 10.5, "tgl": "2026-01-02", "rahasia": "x", "extra": "e1"}},
    {"type": "Feature", "geometry": {"type": "MultiPoint", "coordinates": [[107.16, -6.31], [107.17, -6.32]]},
     "properties": {"nama": "Pos B", "status": 2, "luas": 20, "tgl": "2026-02-03", "rahasia": "y"}},
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [107.18, -6.33]},
     "properties": {"nama": "Pos C", "status": 1, "luas": None, "tgl": None, "rahasia": "z", "extra": {"k": 1}}},
    {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[107.1, -6.3], [107.2, -6.3], [107.2, -6.2], [107.1, -6.3]]]},
     "properties": {"nama": "Kawasan", "status": 2, "luas": 999.25, "tgl": "2026-03-04", "rahasia": "w"}},
    {"type": "Feature", "geometry": None,
     "properties": {"nama": "Tanpa lokasi", "status": 1, "luas": 1, "tgl": "2026-04-05", "rahasia": "v"}},
    {"type": "Feature", "geometry": {"type": "GeometryCollection", "geometries": [{"type": "Point", "coordinates": [107.0, -6.0]}]},
     "properties": {"nama": "Koleksi", "status": 1}},
]  # fmt: skip

FIXTURE_SCHEMA = [
    {"name": "nama", "alias": "Nama", "dataType": "text", "nullable": False},
    {"name": "status", "alias": "Kondisi", "dataType": "integer",
     "domain": {"type": "coded", "values": [{"code": 1, "label": "Baik"}, {"code": 2, "label": "Rusak"}]}},
    {"name": "luas", "dataType": "decimal", "domain": {"type": "range", "min": 0, "max": 1000}},
    {"name": "tgl", "dataType": "date"},
    {"name": "rahasia", "dataType": "text", "defaultValue": "-"},
]  # fmt: skip


def create_fixture(base: str, key: str, restricted_id: str) -> str:
    title = f"Clone check {uuid.uuid4().hex[:8]}"
    fc = {"type": "FeatureCollection", "features": FIXTURE_FEATURES}
    ds = api(base, key, "POST", "/api/assets", {"title": title, "type": "dataset", "access": "private",
                                                "config": {"kind": "vector", "data": fc}})
    ds_id = ds["id"]
    api(base, key, "PUT", f"/api/assets/{ds_id}/schema", {"fields": FIXTURE_SCHEMA})
    api(base, key, "PUT", f"/api/assets/{ds_id}/shares",
        {"principal_type": "user", "principal_id": restricted_id, "permission": "view"})
    api(base, key, "POST", f"/api/assets/{ds_id}/policies", {"name": "tanpa rahasia", "rule": {
        "principal": {"kind": "user", "id": restricted_id},
        "fields": ["nama", "status", "luas", "tgl", "extra"], "editable": False}})
    return ds_id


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


def table(path: str, sql: str) -> list[tuple]:
    db = sqlite3.connect(path)
    try:
        return db.execute(sql).fetchall()
    finally:
        db.close()


def run(base: str, key: str, restricted_key: str, imported: str | None, folder: str, cleanup: list) -> None:
    from geohub_qgis import settings as connection
    from geohub_qgis.edit.changes import detect_changes, row_hash
    from geohub_qgis.network import make_client
    from geohub_qgis.offline import clone as clone_mod
    from geohub_qgis.ui.clone_dialog import IMPORTED_MESSAGE, clone_finished_messages

    manager = QgsApplication.authManager()
    manager.setPasswordHelperEnabled(False)
    check(manager.setMasterPassword("headless-throwaway", True), "master password set on throwaway DB")
    authcfg = connection.create_auth_config("owner", key)
    rcfg = connection.create_auth_config("restricted", restricted_key)
    owner = connection.Connection("owner", base, authcfg)
    restricted = connection.Connection("restricted", base, rcfg)
    client, rclient = make_client(base, authcfg), make_client(base, rcfg)

    restricted_id = rclient.me()["id"]
    ds_id = create_fixture(base, key, restricted_id)
    cleanup.append(ds_id)
    print(f"fixture dataset {ds_id}")

    # ---- owner clone
    info = clone_mod.clone_dataset(client, owner, ds_id, folder, QgsFeedback())
    check(os.path.isfile(info.path) and info.path.endswith(".gpkg"), f"clone written to {Path(info.path).name}")
    check(set(info.layers) == {"point", "polygon", "none"}, f"families {sorted(info.layers)}")
    check(all(n.endswith(s) for n, s in zip(
        [info.layers["point"], info.layers["polygon"], info.layers["none"]], ["_titik", "_area", "_tanpa_geometri"], strict=True)),
        f"layer names {list(info.layers.values())}")
    check(info.skipped == 1, f"GeometryCollection skip count {info.skipped}")

    meta = clone_mod.open_clone(info.path)
    check(meta.asset_id == ds_id and meta.portal_url == base and meta.connection == "owner", "meta asset/portal/connection")
    check(meta.can_write and not meta.imported, "owner clone: can_write true, not imported")
    check(meta.fields is None, f"owner meta fields = null ({meta.fields})")
    check(meta.layer_types == {"point": "Point", "polygon": "Polygon"}, f"layer_types {meta.layer_types}")
    check(set(meta.readonly_fields) == {"extra", "geohub_id", "geohub_version", "geohub_geomtype"},
          f"readonly_fields {meta.readonly_fields}")
    check(meta.cursor > 0 and bool(meta.cloned_at), f"cursor {meta.cursor}, cloned_at {meta.cloned_at}")
    meta_keys = {k for (k,) in table(info.path, "SELECT key FROM geohub_meta")}
    check(meta_keys == {"portal_url", "connection", "asset_id", "title", "cursor", "can_write", "imported", "fields",
                        "readonly_fields", "layer_types", "cloned_at"}, f"geohub_meta keys {sorted(meta_keys)}")
    cols = {t: [r[1] for r in table(info.path, f"PRAGMA table_info({t})")]
            for t in ("geohub_baseline", "geohub_meta", "geohub_conflicts")}
    check(cols == {"geohub_baseline": ["geohub_id", "version", "hash", "props"], "geohub_meta": ["key", "value"],
                   "geohub_conflicts": ["geohub_id", "server", "source"]}, f"system tables {cols}")
    check(table(info.path, "SELECT count(*) FROM geohub_conflicts") == [(0,)], "geohub_conflicts empty")
    gpkg_layers = {r[0] for r in table(info.path, "SELECT table_name FROM gpkg_contents")}
    check(not any(n.startswith("geohub_") for n in gpkg_layers), f"system tables not registered as layers {gpkg_layers}")

    geom_types = dict(table(info.path, "SELECT table_name, geometry_type_name FROM gpkg_geometry_columns"))
    check(geom_types.get(info.layers["point"]) == "MULTIPOINT" and geom_types.get(info.layers["polygon"]) == "MULTIPOLYGON",
          f"multi geometry types {geom_types}")

    rows, baselines = clone_mod.read_rows(info.path)
    check(len(rows) == 5 and len(baselines) == 5, f"5 rows and 5 baselines ({len(rows)}, {len(baselines)})")
    readonly = set(meta.readonly_fields)
    ok_hash = all(
        baselines[r.geohub_id].hash == row_hash(r.wkb, {k: v for k, v in r.attrs.items() if k not in readonly})
        for r in rows
    )
    check(ok_hash, "baseline hash == row_hash(read-back wkb, attrs without readonly)")
    check(detect_changes(rows, baselines, readonly) == [], "detect_changes on untouched clone -> []")
    pulled = {c["id"]: c for c in client.pull(ds_id, 0)["changes"]}
    check(all(baselines[r.geohub_id].version == pulled[r.geohub_id]["version"] for r in rows), "baseline versions match pull")
    by_name = {r.attrs["nama"]: r for r in rows}
    check(by_name["Pos A"].geomtype == "Point" and by_name["Pos B"].geomtype == "MultiPoint", "geohub_geomtype keeps original type")
    check(by_name["Pos A"].geometry["type"] == "MultiPoint", "stored geometry is multi")
    check(by_name["Tanpa lokasi"].wkb is None and by_name["Tanpa lokasi"].geomtype is None, "null geometry row in tanpa_geometri")
    check(by_name["Pos A"].attrs == {"nama": "Pos A", "status": 1, "luas": 10.5, "tgl": "2026-01-02", "rahasia": "x", "extra": "e1"},
          f"typed attrs read back {by_name['Pos A'].attrs}")
    check(by_name["Pos C"].attrs["extra"] == '{"k": 1}', "unregistered object property stored as text")
    check("extra" not in baselines[by_name["Pos A"].geohub_id].props, "baseline props exclude read-only fields")

    # form config persisted as the default style in the GeoPackage
    from qgis.core import QgsFieldConstraints, QgsVectorLayer

    lyr = QgsVectorLayer(f"{info.path}|layername={info.layers['point']}", "p", "ogr")
    f = lyr.fields()
    status = lyr.editorWidgetSetup(f.indexOf("status"))
    check(status.type() == "ValueMap" and status.config().get("map") == [{"Baik": 1}, {"Rusak": 2}],
          f"coded domain -> ValueMap {status.type()} {status.config()}")
    luas = lyr.editorWidgetSetup(f.indexOf("luas"))
    check(luas.type() == "Range" and luas.config().get("Min") == 0 and luas.config().get("Max") == 1000,
          f"range domain -> Range {luas.type()} {luas.config()}")
    check(lyr.attributeAlias(f.indexOf("status")) == "Kondisi", "alias from schema")
    nama_c = f.at(f.indexOf("nama")).constraints()
    check(bool(nama_c.constraints() & QgsFieldConstraints.Constraint.ConstraintNotNull), "required -> not-null constraint")
    check(lyr.defaultValueDefinition(f.indexOf("rahasia")).expression() == "'-'", "default value from schema")
    form = lyr.editFormConfig()
    check(form.readOnly(f.indexOf("extra")), "unregistered field read-only")
    sys_ok = all(lyr.editorWidgetSetup(f.indexOf(c)).type() == "Hidden" and form.readOnly(f.indexOf(c))
                 for c in ("geohub_id", "geohub_version", "geohub_geomtype"))
    check(sys_ok, "system columns hidden and read-only")
    check(lyr.defaultValueDefinition(f.indexOf("geohub_id")).expression() == "uuid('WithoutBraces')", "geohub_id default uuid")
    hidden = {c.name for c in lyr.attributeTableConfig().columns() if c.hidden}
    check({"geohub_id", "geohub_version", "geohub_geomtype"} <= hidden, f"system columns hidden in attribute table {hidden}")
    new = QgsVectorLayerUtils.createFeature(lyr)
    try:
        uuid.UUID(str(new["geohub_id"]))
        check(True, "new feature gets a UUID geohub_id")
    except ValueError:
        check(False, f"new feature gets a UUID geohub_id ({new['geohub_id']!r})")

    # an edit through QGIS shows up as exactly one update with only that property
    lyr.startEditing()
    fid = next(ft.id() for ft in lyr.getFeatures() if ft["nama"] == "Pos A")
    lyr.changeAttributeValue(fid, f.indexOf("status"), 2)
    check(lyr.commitChanges(), "edit committed through QGIS")
    rows2, base2 = clone_mod.read_rows(info.path)
    changes = detect_changes(rows2, base2, readonly)
    check(len(changes) == 1 and changes[0].kind == "update" and changes[0].changed_props == {"status": 2},
          f"edit detected as one update {[(c.kind, c.changed_props) for c in changes]}")
    del lyr

    # write_rows: move a row to a new family, update one, delete one -> baselines follow
    pos_b = by_name["Pos B"].geohub_id
    pos_a = by_name["Pos A"].geohub_id
    kaw = by_name["Kawasan"].geohub_id
    clone_mod.write_rows(info.path, [
        {"id": pos_b, "geometry": {"type": "LineString", "coordinates": [[107.1, -6.1], [107.2, -6.2]]},
         "properties": {"nama": "Pos B", "status": 2, "luas": 20, "tgl": "2026-02-03", "rahasia": "y"}},
        {"id": pos_a, "geometry": {"type": "Point", "coordinates": [107.15, -6.30]},
         "properties": {"nama": "Pos A", "status": 2, "luas": 10.5, "tgl": "2026-01-02", "rahasia": "x", "extra": "e1"}},
    ], [kaw], {pos_b: 7, pos_a: 8})
    layers3 = clone_mod.clone_layers(info.path)
    rows3, base3 = clone_mod.read_rows(info.path)
    check("line" in layers3 and layers3["line"].endswith("_garis"), f"new family layer created {layers3}")
    check(clone_mod.open_clone(info.path).layer_types.get("line") == "LineString", "layer_types updated for new family")
    check(kaw not in base3 and all(r.geohub_id != kaw for r in rows3), "deleted row and baseline gone")
    check(base3[pos_b].version == 7 and base3[pos_a].version == 8, "baseline versions updated")
    check(sum(r.geohub_id == pos_b for r in rows3) == 1, "moved row exists once")
    check(detect_changes(rows3, base3, readonly) == [], "detect_changes after write_rows -> []")
    line = QgsVectorLayer(f"{info.path}|layername={layers3['line']}", "l", "ogr")
    check(line.editorWidgetSetup(line.fields().indexOf("status")).type() == "ValueMap", "new family layer has form config")

    # project + message bar (owner, writable)
    iface = StubIface()
    clone_finished_messages(iface, info)
    root = QgsProject.instance().layerTreeRoot()
    group = root.findGroup(meta.title)
    check(group is not None and len(group.findLayers()) == 4, f"group '{meta.title}' with the clone layers")
    check(all(not n.layer().readOnly() for n in group.findLayers()), "writable clone layers not read-only")
    check(iface.bar.messages[0][0] == "success" and any("GeometryCollection" in t for _, t in iface.bar.messages),
          f"messages {iface.bar.messages}")

    # ---- restricted (view share + field policy) clone
    rinfo = clone_mod.clone_dataset(rclient, restricted, ds_id, folder, QgsFeedback())
    check(rinfo.path != info.path, "second clone gets a new file name")
    rmeta = clone_mod.open_clone(rinfo.path)
    check(not rmeta.can_write, "restricted clone: can_write false")
    check(rmeta.fields is not None and "rahasia" not in rmeta.fields, f"restricted fields {rmeta.fields}")
    rlyr = QgsVectorLayer(f"{rinfo.path}|layername={rinfo.layers['point']}", "r", "ogr")
    check(rlyr.fields().indexOf("rahasia") < 0, "field hidden by policy absent from the clone")
    rrows, rbase = clone_mod.read_rows(rinfo.path)
    check(detect_changes(rrows, rbase, set(rmeta.readonly_fields)) == [], "restricted clone: no changes detected")
    riface = StubIface()
    clone_finished_messages(riface, rinfo)
    rgroup = root.findGroup(f"{rmeta.title} (hanya baca)")
    check(rgroup is not None and all(n.layer().readOnly() for n in rgroup.findLayers()),
          "read-only clone: group suffixed '(hanya baca)' and layers read-only")
    check(any(k == "info" and "hanya baca" in t for k, t in riface.bar.messages), f"messages {riface.bar.messages}")

    # ---- imported dataset
    if imported:
        iinfo = clone_mod.clone_dataset(client, owner, imported, folder, QgsFeedback())
        imeta = clone_mod.open_clone(iinfo.path)
        check(imeta.imported and not imeta.can_write, "imported clone: imported true, can_write false")
        iiface = StubIface()
        clone_finished_messages(iiface, iinfo)
        check(("warning", IMPORTED_MESSAGE) in iiface.bar.messages, f"imported message {iiface.bar.messages}")
        check(root.findGroup(f"{imeta.title} (hanya baca)") is not None, "imported clone group read-only")
    else:
        print("SKIP imported dataset (GEOHUB_TEST_IMPORTED_DATASET not set)")

    # ---- cancel removes the partial file
    canceled = QgsFeedback()
    canceled.cancel()
    before = set(os.listdir(folder))
    try:
        clone_mod.clone_dataset(client, owner, ds_id, folder, canceled)
        check(False, "canceled clone raises")
    except clone_mod.CloneCanceled:
        check(set(os.listdir(folder)) == before, "canceled clone leaves no file")


def check_wiring() -> None:
    """initGui wires *Clone untuk edit…*; the clone dialog defaults to <profile>/GeoHub."""
    from qgis.PyQt.QtCore import QObject, pyqtSignal
    from qgis.PyQt.QtWidgets import QMainWindow, QMenu

    import geohub_qgis
    from geohub_qgis.offline.clone import default_clone_folder
    from geohub_qgis.ui.clone_dialog import CloneDialog

    class Iface(QObject):
        currentLayerChanged = pyqtSignal(object)

        def __init__(self):
            super().__init__()
            self.window = QMainWindow()
            self.plugins = QMenu("Plugins", self.window)

        def mainWindow(self):  # noqa: N802
            return self.window

        def pluginMenu(self):  # noqa: N802
            return self.plugins

        def activeLayer(self):  # noqa: N802
            return None

        def addCustomActionForLayerType(self, *args):  # noqa: N802
            pass

        def addCustomActionForLayer(self, *args):  # noqa: N802
            pass

        def removeCustomActionForLayerType(self, *args):  # noqa: N802
            return True

    iface = Iface()
    plugin = geohub_qgis.classFactory(iface)
    plugin.initGui()
    check(plugin.browser_gui_provider.clone_handler is not None, "initGui sets the clone handler")
    dialog = CloneDialog({"id": "x", "title": "Uji"}, iface.window)
    check(dialog.folder() == default_clone_folder() and default_clone_folder().endswith("GeoHub"),
          f"clone dialog default folder {Path(dialog.folder()).name}")
    plugin.unload()

    # CloneTask reports errors through on_done (run synchronously here, unreachable portal)
    from geohub_qgis.offline.clone import CloneTask
    from geohub_qgis.settings import Connection

    outcome: list = []
    task = CloneTask(Connection("x", "http://127.0.0.1:9", ""), {"id": "x", "title": "x"}, PROFILE,
                     lambda info, error: outcome.append((info, error)))
    check(task.canCancel(), "clone task can be cancelled")
    ok = task.run()
    task.finished(ok)
    check(not ok and len(outcome) == 1 and outcome[0][0] is None and outcome[0][1] is not None,
          f"failed clone task reports the error ({outcome[0][1] if outcome else None})")


def main() -> int:
    base = os.environ.get("GEOHUB_URL", "http://127.0.0.1:18080").rstrip("/")
    key = os.environ.get("GEOHUB_TEST_KEY", "")
    restricted_key = os.environ.get("GEOHUB_TEST_RESTRICTED_KEY", "")
    if not key or not restricted_key:
        print("GEOHUB_TEST_KEY and GEOHUB_TEST_RESTRICTED_KEY are required", file=sys.stderr)
        return 2
    app = QgsApplication([], True, PROFILE)
    app.initQgis()
    print(f"QGIS {Qgis.version()} | profile {PROFILE}")
    folder = os.path.join(PROFILE, "clones")
    cleanup: list[str] = []
    try:
        run(base, key, restricted_key, os.environ.get("GEOHUB_TEST_IMPORTED_DATASET") or None, folder, cleanup)
        check_wiring()
    except Exception as exc:  # noqa: BLE001 - report and fail
        import traceback

        traceback.print_exc()
        FAILURES.append(f"exception: {exc!r}")
    finally:
        for ds_id in cleanup:
            try:
                api(base, key, "DELETE", f"/api/assets/{ds_id}")
            except Exception as exc:  # noqa: BLE001
                print(f"cleanup of {ds_id} failed: {exc}")
        QgsProject.instance().clear()
        app.exitQgis()
        shutil.rmtree(PROFILE, ignore_errors=True)
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nALL CHECKS PASSED")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
