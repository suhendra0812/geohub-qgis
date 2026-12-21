"""Smoke test against a REAL QGIS install: no portal and no network needed.

pytest covers the pure modules; this covers what a stub cannot, which is
handing values to the real Qt/QGIS bindings. It imports every plugin module,
builds the Browser tree, the dialogs and the search dock, runs a background
task through the real task manager, sends PUT/DELETE through the real
transport, re-keys a project layer, and loads/unloads the plugin with QGIS's
mocked interface.

Run it with QGIS's own Python, from a checkout or an extracted zip:

    C:\\OSGeo4W\\bin\\python-qgis.bat scripts\\qgis_smoke.py [path containing geohub_qgis]

The default path is the checkout's ``src``. Exit code 0 means every check passed.
"""

from __future__ import annotations

import importlib
import os
import pkgutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# A throwaway profile and auth DB: nothing written here reaches the user's QGIS.
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="geohub-smoke-profile-")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = tempfile.mkdtemp(prefix="geohub-smoke-auth-")
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "src"))

from qgis.core import QgsApplication, QgsProject, QgsSettings, QgsVectorLayer  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
QgsSettings().setValue("geohub/connections/__smoke__/base_url", "http://127.0.0.1:9")
QgsSettings().setValue("geohub/connections/__smoke__/authcfg", "smoke01")

CHECKS: list[tuple[str, bool, str]] = []
DEAD = "http://127.0.0.1:9"  # nothing listens: every request fails fast


def check(name):
    def wrap(fn):
        try:
            fn()
            CHECKS.append((name, True, ""))
        except Exception:  # noqa: BLE001 - reported below
            CHECKS.append((name, False, traceback.format_exc()))
        return fn

    return wrap


def wait_for(predicate, seconds: float = 10.0) -> None:
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError("timed out")
        app.processEvents()
        time.sleep(0.01)


@check("every module imports")
def _imports():
    import geohub_qgis

    for module in pkgutil.walk_packages(geohub_qgis.__path__, "geohub_qgis."):
        if "._vendor" not in module.name:
            importlib.import_module(module.name)


@check("transport maps network errors for every method")
def _transport():
    from geohub_qgis.network import QgisTransport

    for method, body in (("GET", None), ("POST", b"{}"), ("PUT", b"{}"), ("DELETE", None)):
        response = QgisTransport("").request(method, f"{DEAD}/api/me", body)
        assert response.status == 0 and response.error, (method, response)


@check("background task runs through the task manager")
def _task():
    from geohub_qgis.ui.common import run_in_background

    got = []
    run_in_background("smoke", lambda: 42, lambda result, error: got.append((result, error)))
    wait_for(lambda: got)
    assert got == [(42, None)], got


@check("browser tree: signed in and signed out")
def _browser():
    from geohub_qgis.browser.items import ConnectionItem
    from geohub_qgis.browser.provider import GeoHubDataItemProvider
    from geohub_qgis.settings import Connection

    root = GeoHubDataItemProvider().createDataItem("", None)
    assert root.name() == "GeoHub"
    names = [c.name() for c in ConnectionItem(root, Connection("a", DEAD, "x")).createChildren()]
    assert names == ["Konten Saya", "Dibagikan ke saya", "Favorit", "Organisasi", "Publik"], names
    (only,) = ConnectionItem(root, Connection("b", DEAD, "")).createChildren()
    assert "Belum masuk" in only.name()


@check("dialogs and the search dock build, and report a dead portal")
def _dialogs():
    from qgis.PyQt.QtWidgets import QMainWindow

    from geohub_qgis.settings import Connection
    from geohub_qgis.ui.connection_dialog import ConnectDialog
    from geohub_qgis.ui.item_actions import ItemActions
    from geohub_qgis.ui.item_properties_dialog import ItemPropertiesDialog
    from geohub_qgis.ui.search_dock import SearchDock
    from geohub_qgis.ui.sharing_dialog import SharingDialog

    connection = Connection("__smoke__", DEAD, "smoke01")
    dialog = ConnectDialog(None, connection)
    assert dialog.name_edit.isReadOnly() and dialog.url_edit.text() == DEAD

    class Iface:
        def mainWindow(self):  # noqa: N802 - QGIS API
            return window

    window = QMainWindow()
    actions = ItemActions(Iface(), lambda *_: None)
    properties = ItemPropertiesDialog(connection, "a1", actions)
    sharing = SharingDialog(connection, "a1")
    wait_for(lambda: "Gagal" in properties.status.text() and "Gagal" in sharing.status.text())

    dock = SearchDock(actions)
    assert dock.connection_combo.findData("__smoke__") >= 0
    dock.query_edit.setText("jalan")
    dock.search()
    wait_for(lambda: "gagal" in dock.status.text())


@check("a project layer is re-keyed after signing in again")
def _rekey():
    from geohub_qgis.layer_auth import layer_target, rekey_project_layers
    from geohub_qgis.layer_source import ogc_layer_uri, parse_source
    from geohub_qgis.settings import Connection

    layer = QgsVectorLayer(ogc_layer_uri(DEAD, "a1", "gone001"), "smoke", "OAPIF")
    QgsProject.instance().addMapLayer(layer, False)
    try:
        found = layer_target(layer)
        assert found is not None and found[1].asset_id == "a1", found
        assert rekey_project_layers(Connection("__smoke__", DEAD, "smoke01")) == 1
        assert parse_source(layer.source())["authcfg"] == "smoke01", layer.source()
    finally:
        QgsProject.instance().removeMapLayer(layer.id())


@check("vector tile layer: created, recognised and re-keyed")
def _tiles():
    from geohub_qgis.browser.items import add_dataset_to_map
    from geohub_qgis.layer_auth import layer_target, rekey_project_layers
    from geohub_qgis.layer_source import parse_tile_source
    from geohub_qgis.settings import Connection

    connection = Connection("__smoke__", DEAD, "gone002")
    layer = add_dataset_to_map(connection, {"id": "t1", "title": "Besar", "feature_count": 80_000})
    try:
        assert layer is not None and layer.providerType() == "xyzvectortiles", layer
        assert len(layer.renderer().styles()) == 3
        found = layer_target(layer)
        assert found is not None and found[1].asset_id == "t1", found
        assert rekey_project_layers(Connection("__smoke__", DEAD, "smoke01")) == 1
        assert parse_tile_source(layer.source())["authcfg"] == "smoke01", layer.source()
        # the feature form needs a live portal, so against a dead one it reports failure instead of adding a layer
        assert add_dataset_to_map(connection, {"id": "t1", "title": "Kecil", "feature_count": 10}, tiles=False) is None
    finally:
        if layer is not None:
            QgsProject.instance().removeMapLayer(layer.id())


@check("publish a layer to a fake portal")
def _publish():
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from qgis.core import QgsFeature, QgsFeedback, QgsGeometry
    from qgis.PyQt.QtCore import QDate

    from geohub_qgis.network import make_client
    from geohub_qgis.publish.vector import (
        Column,
        PublishCanceled,
        PublishResult,
        PublishSource,
        prepare_source,
        publish_vector,
    )

    seen = {"created": None, "ops": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def _send(self, payload):
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):  # noqa: N802
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/assets":
                seen["created"] = data
                self._send({"id": "A1", "title": data["title"]})
            elif self.path == "/api/assets/A1/sync":
                seen["ops"] += data["ops"]
                self._send({"results": [{"id": op["id"], "status": "ok", "version": 1} for op in data["ops"]]})
            else:
                self.send_error(404)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        layer = QgsVectorLayer(
            "MultiPolygonZ?crs=EPSG:3857&field=Nama Jalan:string&field=luas:double&field=tgl:date&field=n:integer&field=b:bool",
            "kota",
            "memory",
        )
        for i, wkt in enumerate(
            ("MultiPolygonZ(((0 0 5,0 1000 5,1000 1000 5,0 0 5)))", "MultiPolygonZ(((0 0 1,0 500 1,500 500 1,0 0 1)))")
        ):
            feature = QgsFeature(layer.fields())
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
            feature.setAttributes([f"jalan {i}", float("nan") if i else 1.5, QDate(2026, 12, 21), i, bool(i)])
            layer.dataProvider().addFeatures([feature])
        layer.select(next(layer.getFeatures()).id())
        source = prepare_source(layer, selected_only=True)
        assert (source.geometry_type, source.feature_count) == ("MultiPolygon", 1)
        assert isinstance(source, PublishSource) and isinstance(source.columns[0], Column)
        client = make_client(f"http://127.0.0.1:{server.server_port}", "")
        result = publish_vector(client, source, {"title": "Kota", "access": "org"}, QgsFeedback())
        assert isinstance(result, PublishResult) and not issubclass(PublishCanceled, KeyboardInterrupt)
        assert (result.sent, result.rejected, result.skipped_geometry) == (1, [], 0), result
        config = seen["created"]["config"]
        assert config["geometry_type"] == "MultiPolygon" and seen["created"]["access"] == "org"
        assert [f["name"] for f in config["schema"]] == ["Nama_Jalan", "luas", "tgl", "n", "b"], config
        (op,) = seen["ops"]
        assert op["op"] == "upsert" and "base_version" not in op
        assert op["properties"] == {"Nama_Jalan": "jalan 0", "luas": 1.5, "tgl": "2026-12-21", "n": 0, "b": False}, op
        x, y = op["geometry"]["coordinates"][0][0][1]
        assert 0 < y < 0.01 and len(op["geometry"]["coordinates"][0][0][0]) == 2, op["geometry"]  # lon/lat, no Z
    finally:
        server.shutdown()


@check("publish dialog, drop handler and processing provider")
def _publish_ui_and_processing():
    from qgis.core import QgsProcessingContext, QgsProcessingException, QgsProcessingFeedback

    from geohub_qgis.browser.provider import GeoHubGuiProvider
    from geohub_qgis.processing.provider import (
        CloneDatasetAlgorithm,
        GeoHubProcessingProvider,
        PullLatestAlgorithm,
        PushEditsAlgorithm,
    )
    from geohub_qgis.ui.publish_vector_dialog import PublishVectorDialog

    layer = QgsVectorLayer("Point?crs=EPSG:4326&field=a:integer", "titik", "memory")
    QgsProject.instance().addMapLayer(layer)  # the dialog's layer combo only lists project layers
    dialog = PublishVectorDialog(None, layer)
    assert dialog.title_edit.text() == "titik" and "Point" in dialog.info.text(), dialog.info.text()
    QgsProject.instance().removeMapLayer(layer.id())
    provider = GeoHubGuiProvider(None, lambda _existing: None)
    assert provider.acceptDrop(None, None) is False

    layer = QgsVectorLayer("Point?crs=EPSG:4326&field=a:integer", "titik", "memory")
    registry = QgsApplication.processingRegistry()
    plugin_provider = GeoHubProcessingProvider()
    assert registry.addProvider(plugin_provider)
    try:
        ids = sorted(a.name() for a in plugin_provider.algorithms())
        assert ids == ["clone_dataset", "pull_latest", "push_edits"], ids
        kinds = {type(a) for a in plugin_provider.algorithms()}
        assert kinds == {CloneDatasetAlgorithm, PullLatestAlgorithm, PushEditsAlgorithm}, kinds
        for alg_id in ids:
            assert registry.algorithmById(f"geohub:{alg_id}") is not None
        push = registry.algorithmById("geohub:push_edits")
        context = QgsProcessingContext()
        context.setProject(QgsProject.instance())
        QgsProject.instance().addMapLayer(layer)
        try:
            instance = push.create()
            try:
                instance.initAlgorithm()
                instance.prepareAlgorithm({"CLONE": layer.id()}, context, QgsProcessingFeedback())
            except QgsProcessingException as exc:
                assert "layer clone" in str(exc), exc
            else:
                raise AssertionError("a layer that is not a clone must be refused")
        finally:
            QgsProject.instance().removeMapLayer(layer.id())
    finally:
        registry.removeProvider(plugin_provider)


@check("freeze watch starts and stops")
def _freeze_watch():
    from geohub_qgis import freeze_watch

    os.environ[freeze_watch.ENV_VAR] = "1"
    try:
        watch = freeze_watch.start_if_enabled()
        assert watch is not None
        freeze_watch.stop()
    finally:
        del os.environ[freeze_watch.ENV_VAR]


@check("plugin loads and unloads with the mocked interface")
def _plugin():
    from qgis.testing.mocked import get_iface

    import geohub_qgis

    plugin = geohub_qgis.classFactory(get_iface())
    plugin.initGui()
    plugin.show_search()
    assert plugin.search_dock is not None
    plugin.unload()


for name, ok, detail in CHECKS:
    print(("ok   " if ok else "FAIL ") + name)
    if detail:
        print(detail)
failed = [name for name, ok, _ in CHECKS if not ok]
print(f"{len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed")
sys.stdout.flush()
# Skip interpreter teardown: tearing down QGIS with live Qt widgets crashes it
# on exit, which would hide the result behind a meaningless exit code.
os._exit(1 if failed else 0)
