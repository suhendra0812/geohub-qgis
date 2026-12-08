# GeoHub QGIS plugin

Edit GeoHub layers directly from QGIS and push changes back with conflict detection.

- Targets QGIS 4.x (Qt6) for now; code stays portable to QGIS 3.40 (Qt only via `qgis.PyQt`).
- `geohub_qgis/core/` is pure Python (no `qgis`/`osgeo` imports) and is unit-tested outside QGIS.
- No runtime dependencies beyond the standard library and what QGIS ships.

## Development

```
python -m venv .venv
.venv/bin/pip install pytest        # Scripts\ on Windows
.venv/bin/python -m pytest tests -q
.venv/bin/python build_zip.py --out dist/
```

Install the resulting `dist/geohub_qgis-<version>.zip` via
*Plugins > Manage and Install Plugins > Install from ZIP*.

## Headless check (QGIS side)

`scripts/headless_check_task6.py` exercises the client, connection, auth config,
browser nodes and the OAPIF layer under QGIS Python without a GUI, using a
throwaway profile and auth DB. It needs a running stack, a dataset id and API
keys passed via environment variables (see the script docstring):

```
$env:QT_QPA_PLATFORM='offscreen'
$env:GEOHUB_URL='http://127.0.0.1:18080'
$env:GEOHUB_TEST_KEY='...'; $env:GEOHUB_TEST_DATASET='...'
$env:GEOHUB_TEST_RESTRICTED_KEY='...'   # optional: user with a row/field policy
& C:\OSGeo4W\bin\python-qgis.bat scripts\headless_check_task6.py
```

## Manual tests

Run in QGIS 4.x against a local stack, with the plugin installed from
`build_zip.py` output (*Plugins > Manage and Install Plugins > Install from ZIP*).
Prepare: a dataset with a row/field policy (e.g. only `district = Cikarang`,
only fields `name`, `district`) for a non-owner user who has it shared, and an
API key for that user and one for the owner (*Profil > API key* in GeoHub).

Connect, browse and view:

1. *Plugins > GeoHub > Hubungkan…* with name, portal URL and a valid key →
   "Terhubung sebagai {display_name}"; a *GeoHub* node with the connection
   appears in the Browser panel. *Settings > Options > Authentication* lists a
   "GeoHub - {name}" config of type API Header; the key is not in
   `QGIS3.ini`/`QGIS.ini`.
2. Same dialog with a wrong key → error "API key ditolak oleh server: …", the
   dialog stays open and no connection or auth config is left behind.
3. Same dialog with an unreachable URL → "Tidak dapat menghubungi portal: …".
4. Browser: expand the connection → *Konten Saya* (folders, then datasets
   outside folders), *Dibagikan ke saya*, *Organisasi* each list the expected
   datasets; tables show a table icon and only *Clone untuk edit…* (disabled
   until cloning is available).
5. Right-click a vector dataset → *Tambahkan ke peta* (and double-click) adds
   an OAPIF layer named after the dataset; its features match the web map.
6. Connected as the restricted user, add the policy-restricted dataset → only
   the permitted rows are shown and the attribute table only has the permitted
   columns.
7. Right-click the connection → *Hapus koneksi* removes it from the Browser and
   its auth config from the Auth Manager.
