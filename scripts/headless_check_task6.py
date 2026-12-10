"""Headless check of the QGIS-side client, connection and browser code (Task 6).

Runs under QGIS Python against a running GeoHub stack. It uses a throwaway
QGIS profile and auth DB, so the user's real QGIS profile is never touched.

Environment:
  GEOHUB_URL              portal base URL (default http://127.0.0.1:18080)
  GEOHUB_TEST_KEY         API key of a user who can see GEOHUB_TEST_DATASET in full
  GEOHUB_TEST_DATASET     id of a non-table dataset (vector) to view via OGC
  GEOHUB_TEST_RESTRICTED_KEY  optional: API key of a user with a row/field policy on it

Example (PowerShell):
  $env:QT_QPA_PLATFORM='offscreen'
  & C:\\OSGeo4W\\bin\\python-qgis.bat scripts\\headless_check_task6.py

Exits non-zero on the first failed check. Keys are never printed.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

PROFILE = tempfile.mkdtemp(prefix="geohub-qgis-check-")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = PROFILE
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from qgis.core import Qgis, QgsApplication, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import QUrl  # noqa: E402
from qgis.PyQt.QtNetwork import QNetworkRequest  # noqa: E402

FAILURES: list[str] = []


def check(cond: bool, label: str) -> None:
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        FAILURES.append(label)


def live_features(client, asset_id: str) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    cursor = 0
    while True:
        page = client.pull(asset_id, cursor)
        for change in page["changes"]:
            if change["deleted"]:
                rows.pop(change["id"], None)
            else:
                rows[change["id"]] = change["feature"]
        cursor = page["cursor"]
        if not page["has_more"]:
            return rows


def ogc_layer(base: str, asset_id: str, authcfg: str) -> QgsVectorLayer:
    from geohub_qgis.browser.items import ogc_layer_uri

    # Same URI string the browser builds: url='{base}/ogc' typename='{id}' authcfg='{authcfg}'
    return QgsVectorLayer(ogc_layer_uri(base, asset_id, authcfg), "check", "OAPIF")


def check_plugin_lifecycle() -> None:
    """classFactory / initGui / unload with a stub iface (offscreen GUI)."""
    from qgis.gui import QgsGui
    from qgis.PyQt.QtCore import QObject, pyqtSignal
    from qgis.PyQt.QtWidgets import QMainWindow, QMenu

    import geohub_qgis
    from geohub_qgis.ui.connection_dialog import ConnectDialog

    class StubIface(QObject):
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

    iface = StubIface()
    plugin = geohub_qgis.classFactory(iface)
    plugin.initGui()
    texts = [a.text() for a in plugin.menu.actions() if not a.isSeparator()]
    check(texts == ["Hubungkan…", "Kirim edit", "Ambil terbaru", "Konflik…", "Clone ulang", "Tentang"],
          f"GeoHub menu actions {texts}")
    registry = QgsApplication.dataItemProviderRegistry()
    check(registry.provider("GeoHub") is not None, "browser data item provider registered")
    gui_names = [g.name() for g in QgsGui.dataItemGuiProviderRegistry().providers()]
    check("GeoHub" in gui_names, "browser GUI provider registered")
    dialog = ConnectDialog(iface.window)
    check(dialog.key_edit.echoMode().name == "Password", "API key field is masked")
    plugin.unload()
    check(registry.provider("GeoHub") is None, "unload removes the browser provider")


def run(base: str, key: str, dataset: str, restricted_key: str | None) -> None:
    # 1. imports
    import geohub_client
    import geohub_qgis.browser.items as browser
    import geohub_qgis.browser.provider  # noqa: F401
    import geohub_qgis.plugin  # noqa: F401
    import geohub_qgis.settings as connection
    import geohub_qgis.ui.connection_dialog  # noqa: F401
    from geohub_qgis.network import make_client

    check(True, "imports: geohub_client, network, settings, browser, ui, plugin")
    ApiError = geohub_client.ApiError

    # 2. auth config (throwaway auth DB) and /api/me
    manager = QgsApplication.authManager()
    check(Path(manager.authenticationDatabasePath()).parent.samefile(PROFILE), "auth DB lives in the temp profile")
    manager.setPasswordHelperEnabled(False)
    check(manager.setMasterPassword("headless-throwaway", True), "master password set on throwaway DB")
    authcfg = connection.create_auth_config("headless", key)
    check(bool(authcfg), "create_auth_config returns an id")
    method = manager.configAuthMethodKey(authcfg)
    check(method == "APIHeader", f"auth config method is APIHeader ({method})")
    req = QNetworkRequest(QUrl(base))
    manager.updateNetworkRequest(req, authcfg)
    header = bytes(req.rawHeader(b"Authorization")).decode()
    check(header == f"Bearer {key}", "auth config adds 'Authorization: Bearer <key>'")

    client = make_client(base, authcfg)
    me = client.me()
    check(bool(me.get("display_name")), f"me() -> display_name {me.get('display_name')!r}")

    conn = connection.Connection("headless", base, authcfg)
    connection.save_connection(conn)
    check(conn in connection.load_connections(), "save_connection / load_connections round-trip")
    leaked = [p for p in Path(PROFILE).rglob("*") if p.is_file() and key.encode() in p.read_bytes()]
    check(not leaked, "API key not stored in plain text anywhere in the profile")

    # 3. listing, detail, pull, errors
    datasets = client.assets()
    check(all(a["type"] == "dataset" for a in datasets), f"assets() returns only datasets ({len(datasets)})")
    check(any(a["id"] == dataset for a in datasets), "assets() includes the test dataset")
    mine = client.assets(owner="me")
    check(all(a.get("owner_id") == me["id"] for a in mine), f"assets(owner='me') only own ({len(mine)})")
    folders = client.folders()
    check(isinstance(folders, list), f"folders() -> list ({len(folders)})")
    detail = client.asset(dataset)
    check(detail["id"] == dataset, f"asset(id) -> {detail.get('title')!r}")
    pull = client.pull(dataset, 0)
    check({"changes", "cursor", "has_more", "can_write", "fields"} <= pull.keys(), "pull(id, 0) shape")
    try:
        client.asset("00000000-0000-0000-0000-000000000000")
        check(False, "unknown asset raises ApiError")
    except ApiError as exc:
        check(exc.status == 404 and bool(exc.message), f"unknown asset -> ApiError {exc.status}: {exc.message}")

    bad_cfg = connection.create_auth_config("wrong", "ghk_wrong_key_for_headless_check")
    try:
        make_client(base, bad_cfg).me()
        check(False, "wrong key raises ApiError")
    except ApiError as exc:
        check(exc.status == 401, f"wrong key -> ApiError {exc.status}: {exc.message}")
    connection.remove_auth_config(bad_cfg)
    check(bad_cfg not in manager.configIds(), "remove_auth_config deletes the config")

    # 4. OGC layer matches what the user may see
    rows = live_features(client, dataset)
    layer = ogc_layer(base, dataset, authcfg)
    check(layer.isValid(), "OAPIF layer is valid")
    check(layer.featureCount() == len(rows), f"OAPIF feature count {layer.featureCount()} == pull {len(rows)}")

    # Browser nodes (populated synchronously here; QGIS does it in worker threads)
    conn_item = browser.ConnectionItem(None, conn)
    nodes = {n.name(): n for n in conn_item.createChildren()}
    check(list(nodes) == ["Konten Saya", "Dibagikan ke saya", "Organisasi"], f"connection nodes {list(nodes)}")
    for name, node in nodes.items():
        kids = node.createChildren()
        errors = [k.name() for k in kids if k.type() == Qgis.BrowserItemType.Error]
        check(not errors, f"node {name!r}: {len(kids)} children, no errors {errors}")
    mine_ids = {getattr(k, "asset", {}).get("id") for k in nodes["Konten Saya"].createChildren()}
    owned = next(a for a in datasets if a["id"] == dataset).get("owner_id") == me["id"]
    if owned and detail.get("folder_id") is None:
        check(dataset in mine_ids, "test dataset listed under Konten Saya")

    if restricted_key:
        rcfg = connection.create_auth_config("restricted", restricted_key)
        rclient = make_client(base, rcfg)
        rme = rclient.me()
        check(rme["id"] != me["id"], f"restricted user {rme.get('display_name')!r}")
        rrows = live_features(rclient, dataset)
        rpull = rclient.pull(dataset, 0)
        rlayer = ogc_layer(base, dataset, rcfg)
        check(rlayer.isValid(), "restricted OAPIF layer is valid")
        check(
            rlayer.featureCount() == len(rrows) < len(rows),
            f"restricted OAPIF count {rlayer.featureCount()} == pull {len(rrows)} < full {len(rows)}",
        )
        allowed = set(rpull["fields"]) if isinstance(rpull["fields"], list) else None
        names = {f.name() for f in rlayer.fields()} - {"id", "fid", "gml_id"}
        check(allowed is not None and names <= allowed, f"restricted OAPIF fields {sorted(names)} within {allowed}")
        values = {f["district"] for f in rlayer.getFeatures()} if "district" in names else set()
        expected = {r["properties"].get("district") for r in rrows.values()}
        check(values == expected, f"restricted OAPIF rows {sorted(values)} == pull rows {sorted(expected)}")
        shared = browser.ConnectionItem(None, connection.Connection("r", base, rcfg)).createChildren()[1]
        check(
            dataset in {getattr(k, "asset", {}).get("id") for k in shared.createChildren()},
            "test dataset listed under 'Dibagikan ke saya' for the restricted user",
        )


def main() -> int:
    base = os.environ.get("GEOHUB_URL", "http://127.0.0.1:18080").rstrip("/")
    key = os.environ.get("GEOHUB_TEST_KEY", "")
    dataset = os.environ.get("GEOHUB_TEST_DATASET", "")
    if not key or not dataset:
        print("GEOHUB_TEST_KEY and GEOHUB_TEST_DATASET are required", file=sys.stderr)
        return 2
    app = QgsApplication([], True, PROFILE)  # GUI enabled for dialogs; use QT_QPA_PLATFORM=offscreen
    app.initQgis()
    print(f"QGIS {Qgis.version()} | profile {PROFILE}")
    try:
        run(base, key, dataset, os.environ.get("GEOHUB_TEST_RESTRICTED_KEY") or None)
        check_plugin_lifecycle()
    except Exception as exc:  # noqa: BLE001 - report and fail
        import traceback

        traceback.print_exc()
        FAILURES.append(f"exception: {exc!r}")
    finally:
        app.exitQgis()
        shutil.rmtree(PROFILE, ignore_errors=True)
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nALL CHECKS PASSED")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
