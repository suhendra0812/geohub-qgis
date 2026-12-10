# Development

## Repository layout

```
src/
  geohub_client/        stdlib-only REST client (no QGIS); vendored into the plugin zip
    client.py           endpoints, paging, JSON and error mapping
    transport.py        Transport protocol: the network seam
    errors.py, urls.py
  geohub_qgis/          the QGIS plugin (zip root)
    __init__.py         classFactory + alias for the vendored client
    plugin.py           menu, layer context menu, lifecycle
    network.py          QgisTransport on QgsBlockingNetworkRequest + make_client()
    settings.py         connections in QgsSettings, API keys in the Auth Manager
    qgis_compat.py      the only place QGIS 3.40 / 4.x differences live
    browser/            Browser panel items and providers
    edit/               change detection, push, pull, conflicts (pure) + sync.py (QGIS)
    offline/            clone GeoPackage layout (pure) + clone.py (QGIS)
    ui/                 dialogs and the UI side of each sync flow
scripts/                make_zip.py, install_local.py, headless QGIS checks
tests/
  client/               geohub_client against a stub transport
  plugin/               pure plugin modules (no QGIS needed)
  packaging/            the zip: layout, vendoring, changelog
docs/
```

Rules, enforced by `tests/conftest.py`:

- `geohub_client` and the pure modules of `edit/` and `offline/` never import
  `qgis` or `osgeo`; they are tested without QGIS.
- Qt is imported only through `qgis.PyQt`; use `exec()`, not `exec_()`.
- No runtime dependencies beyond the standard library and what QGIS ships.

### How the client gets into QGIS

`scripts/make_zip.py` copies `src/geohub_client` to
`geohub_qgis/_vendor/geohub_client`. When QGIS imports `geohub_qgis`, its
`__init__` registers that copy in `sys.modules` as `geohub_client`, so plain
`import geohub_client` works in the plugin and inside the client itself. In a
source checkout (`src/` on the path) there is no `_vendor` and the `src/` copy
is used.

## Setup and checks

```
python -m venv .venv
.venv/bin/pip install -e ".[dev]"          # Scripts\ on Windows
.venv/bin/python -m ruff check src tests scripts
.venv/bin/python -m mypy
.venv/bin/python -m pytest
.venv/bin/python scripts/make_zip.py       # dist/geohub_qgis-<version>.zip
.venv/bin/python scripts/install_local.py  # into the default QGIS 4 profile
```

Install the zip via *Plugins > Manage and Install Plugins > Install from ZIP*.

## Releasing

The version follows GeoHub's; see [VERSIONING.md](VERSIONING.md) for the
numbering and the release steps (`scripts/bump_version.py`, a `vX.Y.Z` tag, and
the `Release` workflow). `make_zip.py` writes the newest CHANGELOG entries into
the zip's `metadata.txt`, where QGIS shows them.

## Headless checks (QGIS side)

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

`scripts/headless_check_task8.py` checks push, pull, conflict resolution and
re-clone. It creates (and deletes) its own fixture dataset with the owner key,
shares it with *edit* permission with a second user under row policies, and
makes that user's edits over REST. With an imported dataset it **detaches**
that dataset:

```
$env:GEOHUB_TEST_KEY='...'              # read/write key of a user who may create datasets
$env:GEOHUB_TEST_OTHER_KEY='...'        # read/write key of another member of the same organisation
$env:GEOHUB_TEST_READONLY_KEY='...'     # optional: read-only key of the GEOHUB_TEST_KEY user
$env:GEOHUB_TEST_IMPORTED_DATASET='...' # optional: imported dataset managed by that user (gets detached)
& C:\OSGeo4W\bin\python-qgis.bat scripts\headless_check_task8.py
```

`scripts/headless_check_clone_source.py` checks that a clone is recognised from
the layer source alone: its GeoPackage opened by hand (no `geohub/clone`
property) and after the clone folder was moved, including a push from each. It
also checks the portal check of the connection, the warning for rows without
`geohub_id` and that clone layers are read-only while a pull runs. It needs only
`GEOHUB_TEST_KEY` (creates and deletes its own fixture dataset):

```
$env:GEOHUB_TEST_KEY='...'              # read/write key of a user who may create datasets
& C:\OSGeo4W\bin\python-qgis.bat scripts\headless_check_clone_source.py
```

## Distribution

The plugin is shared as a zip; there is no plugin repository (`plugins.xml`)
yet, and the GeoHub portal neither builds nor serves it.

1. Publish a version (see [VERSIONING.md](VERSIONING.md)). The tag's GitHub
   Release carries `geohub_qgis-<version>.zip`. For a local build,
   `python scripts/make_zip.py` gives the same zip in `dist/`, and every CI run
   uploads one as an artifact (`geohub-qgis-plugin-py3.12`).
2. Hand the zip to users, who install it with *Plugins > Manage and Install
   Plugins > Install from ZIP*. QGIS does not update a zip install by itself;
   users install the next zip the same way.
