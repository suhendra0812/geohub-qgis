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

`scripts/headless_check_task7.py` checks cloning to a GeoPackage the same way.
It creates (and afterwards deletes) its own fixture dataset with the owner key,
shares it read-only with a second user under a field policy, and optionally
clones an imported dataset:

```
$env:GEOHUB_TEST_KEY='...'              # read/write key of a user who may create datasets
$env:GEOHUB_TEST_RESTRICTED_KEY='...'   # key of another member of the same organisation
$env:GEOHUB_TEST_IMPORTED_DATASET='...' # optional: id of an imported dataset
& C:\OSGeo4W\bin\python-qgis.bat scripts\headless_check_task7.py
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
   datasets; tables show a table icon and only *Clone untuk edit…*.
5. Right-click a vector dataset → *Tambahkan ke peta* (and double-click) adds
   an OAPIF layer named after the dataset; its features match the web map.
6. Connected as the restricted user, add the policy-restricted dataset → only
   the permitted rows are shown and the attribute table only has the permitted
   columns.
7. Right-click the connection → *Hapus koneksi* removes it from the Browser and
   its auth config from the Auth Manager.

Clone to GeoPackage (prepare a dataset with points, polygons, one feature
without geometry and one GeometryCollection; a coded-value domain on one field;
a policy that hides one field from the restricted user, who has the dataset
shared with *view* permission; and an imported dataset):

8. Right-click the mixed dataset → *Clone untuk edit…* → the folder defaults to
   `<QGIS profile>/GeoHub`; *Clone* → progress in the task bar, then a group
   named after the dataset with 3 layers `<title>_titik`, `<title>_area`,
   `<title>_tanpa_geometri`; message bar "Clone selesai: 3 layer di …" and
   "1 fitur GeometryCollection tidak di-clone.".
9. Open a feature form → the coded-domain field is a dropdown showing the
   labels; the range field is a spin box; `geohub_id`, `geohub_version`,
   `geohub_geomtype` are not shown in the form or the attribute table; an
   unregistered property is visible but not editable; a required field is
   flagged when left empty.
10. Add a feature → it gets a `geohub_id` UUID automatically (Identify shows it).
11. Connected as the restricted user, clone the same dataset → the hidden field
    is not in the layers; the group is named "<title> (hanya baca)", the layers
    cannot be put into edit mode, and the message bar says "Anda hanya punya
    akses baca ke dataset ini; clone dibuka hanya baca.".
12. Clone the imported dataset → group "<title> (hanya baca)", layers read-only,
    message bar "Diimpor dari sumber data — bisa diedit setelah dilepas dari
    sumber".
13. Cloning the same dataset twice creates a second file (`<title> (2).gpkg`);
    cancelling a clone in the task manager leaves no file behind.
