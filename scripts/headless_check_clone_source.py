"""Headless check: clones are recognised from the layer source, plus sync hardening.

Runs under QGIS Python against a running GeoHub stack, with a throwaway QGIS
profile and auth DB. It creates its own fixture dataset with the owner key and
deletes it again at the end. Checked:

- the clone's GeoPackage layers opened by hand (no ``geohub/clone`` property)
  are recognised as a clone, get the sync actions and *Kirim edit* works;
- the same after the clone folder was moved (stale property from a saved
  project), including a push of an edit made in the moved copy;
- a connection re-pointed at another portal is refused, a trailing slash is not;
- rows without ``geohub_id`` are counted and reported, never pushed;
- clone layers are read-only while a pull runs and get their edit mode back.

Environment:
  GEOHUB_URL       portal base URL (default http://127.0.0.1:18080)
  GEOHUB_TEST_KEY  read/write API key of a user who may create datasets

Example (PowerShell):
  $env:QT_QPA_PLATFORM='offscreen'
  & C:\\OSGeo4W\\bin\\python-qgis.bat scripts\\headless_check_clone_source.py

Exits non-zero if any check fails. Keys are never printed.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

PROFILE = tempfile.mkdtemp(prefix="geohub-qgis-check-")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = PROFILE
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from qgis.core import Qgis, QgsApplication, QgsFeature, QgsFeedback, QgsGeometry, QgsProject, QgsVectorLayer  # noqa: E402

FAILURES: list[str] = []


def check(cond: bool, label: str) -> None:
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        FAILURES.append(label)


def api(base: str, key: str, method: str, path: str, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Authorization", f"Bearer {key}")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req) as res:  # noqa: S310 - local test stack
        raw = res.read()
    return json.loads(raw) if raw else None


def create_fixture(base: str, key: str) -> str:
    features = [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [107.1 + i / 100, -6.3]},
         "properties": {"nama": nama, "n": i}}
        for i, nama in enumerate(["Satu", "Dua", "Tiga"], start=1)
    ]  # fmt: skip
    ds = api(base, key, "POST", "/api/assets", {
        "title": f"geohub_sumber {uuid.uuid4().hex[:8]}", "type": "dataset", "access": "private",
        "config": {"kind": "vector", "data": {"type": "FeatureCollection", "features": features}},
    })  # fmt: skip
    api(base, key, "PUT", f"/api/assets/{ds['id']}/schema",
        {"fields": [{"name": "nama", "dataType": "text"}, {"name": "n", "dataType": "integer"}]})
    return ds["id"]


def server_names(base: str, key: str, ds_id: str) -> dict[str, dict]:
    page = api(base, key, "GET", f"/api/assets/{ds_id}/sync?since=0&limit=5000")
    return {c["feature"]["properties"]["nama"]: c for c in page["changes"] if not c.get("deleted")}


class StubBar:
    def __init__(self):
        self.messages: list[tuple[str, str]] = []

    def pushWarning(self, _title, text):  # noqa: N802
        self.messages.append(("warning", text))

    def pushCritical(self, _title, text):  # noqa: N802
        self.messages.append(("critical", text))

    def pushInfo(self, _title, text):  # noqa: N802
        self.messages.append(("info", text))

    def pushSuccess(self, _title, text):  # noqa: N802
        self.messages.append(("success", text))


def make_iface():
    from qgis.PyQt.QtCore import QObject, pyqtSignal
    from qgis.PyQt.QtWidgets import QMainWindow, QMenu

    class Iface(QObject):
        currentLayerChanged = pyqtSignal(object)

        def __init__(self):
            super().__init__()
            self.window = QMainWindow()
            self.plugins = QMenu("Plugins", self.window)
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

        def addCustomActionForLayerType(self, *args):  # noqa: N802
            pass

        def addCustomActionForLayer(self, action, layer):  # noqa: N802
            self.layer_actions.append((action.text(), layer.id()))

        def removeCustomActionForLayerType(self, action):  # noqa: N802
            return True

    return Iface()


def open_by_hand(path: str, project: QgsProject, stale: str | None = None) -> list[QgsVectorLayer]:
    """Add the clone's layers as a user would via *Add Vector Layer* (no plugin involved)."""
    from geohub_qgis.offline.clone import CLONE_PROPERTY, clone_layers

    layers = []
    for name in clone_layers(path).values():
        layer = QgsVectorLayer(f"{path}|layername={name}", name, "ogr")
        if stale:
            layer.setCustomProperty(CLONE_PROPERTY, stale)
        project.addMapLayer(layer)
        layers.append(layer)
    return layers


def same(a: str | None, b: str) -> bool:
    return bool(a) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def run(base: str, key: str, folder: str, cleanup: list) -> None:
    import geohub_client
    import geohub_qgis
    from geohub_qgis import settings as connection
    from geohub_qgis.edit import sync
    from geohub_qgis.network import make_client
    from geohub_qgis.offline import clone as clone_mod
    from geohub_qgis.ui.push_edits_dialog import push_summary_text

    manager = QgsApplication.authManager()
    manager.setPasswordHelperEnabled(False)
    check(manager.setMasterPassword("headless-throwaway", True), "master password set on throwaway DB")
    authcfg = connection.create_auth_config("owner", key)
    owner = connection.Connection("owner", base, authcfg)
    connection.save_connection(owner)
    client = make_client(base, authcfg)
    ds = create_fixture(base, key)
    cleanup.append(ds)
    print(f"fixture dataset {ds}")
    project = QgsProject.instance()

    info = clone_mod.clone_dataset(client, owner, ds, folder, QgsFeedback())
    path = info.path
    point_layer = info.layers["point"]

    # ---------------------------------------------------------------- opened by hand
    layers = open_by_hand(path, project)
    layer = layers[0]
    check(layer.isValid(), "clone layer opened by hand is valid")
    check(sync.project_clone_paths(project) and same(sync.project_clone_paths(project)[0], path),
          f"hand-opened layer recognised as a clone {sync.project_clone_paths(project)}")
    check(same(layer.customProperty(clone_mod.CLONE_PROPERTY), path), "geohub/clone property filled in from the source")
    check(len(sync.project_clone_layers(path, project)) == len(layers), "project_clone_layers finds the hand-opened layers")
    other = QgsVectorLayer("Point?crs=EPSG:4326", "bukan clone", "memory")
    project.addMapLayer(other)
    check(clone_mod.layer_clone_path(other) is None, "a memory layer is not a clone")
    plain = os.path.join(PROFILE, "biasa.gpkg")
    shutil.copyfile(path, plain)
    import sqlite3

    db = sqlite3.connect(plain)
    db.execute("DELETE FROM geohub_meta")
    db.commit()
    db.close()
    plain_layer = QgsVectorLayer(f"{plain}|layername={point_layer}", "biasa", "ogr")
    check(plain_layer.isValid() and clone_mod.layer_clone_path(plain_layer) is None, "a GeoPackage without clone metadata is not a clone")

    iface = make_iface()
    plugin = geohub_qgis.classFactory(iface)
    plugin.initGui()
    check({lid for _, lid in iface.layer_actions} == {x.id() for x in layers}, "sync actions added to the hand-opened layers only")
    iface.active = layer
    iface.currentLayerChanged.emit(layer)
    check(same(plugin.current_clone(), path), "current_clone resolves the hand-opened layer")
    check(plugin.push_action.isEnabled() and plugin.pull_action.isEnabled(), "Kirim edit / Ambil terbaru enabled")
    plugin.unload()

    fid = next(f.id() for f in layer.getFeatures() if f["nama"] == "Satu")
    layer.startEditing()
    layer.changeAttributeValue(fid, layer.fields().indexOf("n"), 11)
    check(layer.commitChanges(), "edit saved in the hand-opened layer")
    changes, _ = sync.pending_changes(path)
    check([c.kind for c in changes] == ["update"], f"one pending update ({[c.kind for c in changes]})")
    result = sync.push_clone(path, sync.client_for_clone(path), QgsFeedback())
    check(len(result.accepted) == 1 and not result.error, f"push from the hand-opened clone accepted ({result.accepted}, {result.error})")
    check(server_names(base, key, ds)["Satu"]["feature"]["properties"]["n"] == 11, "server has n = 11")
    project.removeAllMapLayers()
    del layer, layers, plain_layer

    # ---------------------------------------------------------------- moved folder
    moved_folder = os.path.join(PROFILE, "dipindah")
    # Copy, then remove the original (Windows may still hold a pooled OGR handle on it).
    shutil.copytree(folder, moved_folder)
    shutil.rmtree(folder, ignore_errors=True)
    moved = os.path.join(moved_folder, os.path.basename(path))
    check(os.path.isfile(moved), f"clone folder moved (original removed: {not os.path.exists(path)})")
    layers = open_by_hand(moved, project, stale=path)
    layer = layers[0]
    check(same(clone_mod.layer_clone_path(layer), moved), "moved clone recognised from the layer source")
    check(same(layer.customProperty(clone_mod.CLONE_PROPERTY), moved), "stale geohub/clone property refreshed to the new path")
    check([same(p, moved) for p in sync.project_clone_paths(project)] == [True], "project lists only the moved clone")
    iface = make_iface()
    plugin = geohub_qgis.classFactory(iface)
    plugin.initGui()
    iface.active = layer
    iface.currentLayerChanged.emit(layer)
    check(same(plugin.current_clone(), moved) and plugin.push_action.isEnabled(), "moved clone: Kirim edit enabled")
    plugin.unload()
    fid = next(f.id() for f in layer.getFeatures() if f["nama"] == "Dua")
    layer.startEditing()
    layer.changeAttributeValue(fid, layer.fields().indexOf("nama"), "Dua dipindah")
    check(layer.commitChanges(), "edit saved in the moved clone")
    result = sync.push_clone(moved, sync.client_for_clone(moved), QgsFeedback())
    check(len(result.accepted) == 1 and not result.error, f"push from the moved clone accepted ({result.accepted}, {result.error})")
    check("Dua dipindah" in server_names(base, key, ds), "server has the edit made in the moved clone")

    # ---------------------------------------------------------------- connection portal check
    connection.save_connection(connection.Connection("owner", base + "/", authcfg))
    check(isinstance(sync.client_for_clone(moved), geohub_client.GeoHubClient), "connection URL with a trailing slash accepted")
    connection.save_connection(connection.Connection("owner", "https://portal-lain.example.id", authcfg))
    try:
        sync.client_for_clone(moved)
        refused = ""
    except sync.SyncError as exc:
        refused = str(exc)
    check("portal-lain.example.id" in refused and "Hubungkan" in refused, f"connection re-pointed at another portal refused ({refused})")
    connection.save_connection(owner)

    # ---------------------------------------------------------------- rows without geohub_id
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromWkt("MultiPoint ((107.5 -6.5))"))
    feature.setAttribute("nama", "Tanpa id")
    layer.startEditing()
    layer.addFeature(feature)  # addFeature applies no default values: geohub_id stays NULL
    check(layer.commitChanges(), "row without geohub_id saved")
    check(clone_mod.unidentified_rows(moved) == 1, f"unidentified rows counted ({clone_mod.unidentified_rows(moved)})")
    changes, held = sync.pending_changes(moved)
    check(changes == [], "row without geohub_id is not a pending change")
    check("1 fitur tanpa geohub_id" in push_summary_text({"create": 0, "update": 1, "delete": 0}, held, 1),
          "push summary mentions the row without geohub_id")
    result = sync.push_clone(moved, sync.client_for_clone(moved), QgsFeedback())
    check(result.unidentified == 1 and result.total == 0, f"push result reports it ({result.unidentified}, {result.total})")

    # ---------------------------------------------------------------- pull blocks edits
    second = layers[1] if len(layers) > 1 else None
    layer.startEditing()
    lock = sync.lock_clone_layers(moved, project)
    check(layer.readOnly() and not layer.isEditable(), "pull lock: layer read-only and out of edit mode")
    check(not layer.startEditing(), "pull lock: edit mode cannot be entered")
    pulled = sync.pull_clone(moved, sync.client_for_clone(moved), QgsFeedback())
    sync.unlock_clone_layers(lock, project)
    check(not layer.readOnly() and layer.isEditable(), "after the pull: writable and back in edit mode")
    check(not pulled.conflicts, f"pull without conflicts ({len(pulled.conflicts)})")
    if second is not None:
        check(not second.readOnly() and not second.isEditable(), "layer not in edit mode before stays so")
    fid = next(f.id() for f in layer.getFeatures() if f["nama"] == "Tiga")
    layer.changeAttributeValue(fid, layer.fields().indexOf("n"), 33)
    lock = sync.lock_clone_layers(moved, project)
    check(layer.isEditable() and layer.isModified() and layer.id() not in lock.states, "layer with unsaved edits is left alone")
    sync.unlock_clone_layers(lock, project)
    check(sync.reload_clone_layers(moved, project) == [layer.name()], "reload reports the layer that kept unsaved edits")
    layer.rollBack()
    project.removeAllMapLayers()


def main() -> int:
    base = os.environ.get("GEOHUB_URL", "http://127.0.0.1:18080").rstrip("/")
    key = os.environ.get("GEOHUB_TEST_KEY", "")
    if not key:
        print("GEOHUB_TEST_KEY is required", file=sys.stderr)
        return 2
    app = QgsApplication([], True, PROFILE)
    app.initQgis()
    print(f"QGIS {Qgis.version()} | profile {PROFILE}")
    folder = os.path.join(PROFILE, "clones")
    cleanup: list[str] = []
    try:
        run(base, key, folder, cleanup)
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
