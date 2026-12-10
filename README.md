# GeoHub QGIS plugin

Edit GeoHub layers directly from QGIS and push changes back with conflict detection.

- Browse GeoHub datasets in the QGIS Browser panel and view them as OGC API
  Features layers.
- Clone a dataset into a local GeoPackage, edit it, then push the edits back
  through the GeoHub sync API; pull server changes and resolve conflicts.
- Targets QGIS 4.x (Qt6); the code stays portable to QGIS 3.40 (Qt only via
  `qgis.PyQt`).
- No runtime dependencies beyond the standard library and what QGIS ships.

## Install

The plugin is distributed as a zip, `geohub_qgis-<version>.zip`: build it with
`python scripts/make_zip.py` (or take the `geohub-qgis-plugin-py3.12` artifact of a CI
run), then in QGIS use *Plugins > Manage and Install Plugins > Install from ZIP*.
To update, install the newer zip the same way.

## Repository

Two packages under `src/`:

- `geohub_client`: a stdlib-only client for the GeoHub REST API, free of QGIS
  imports. It is vendored into the plugin zip.
- `geohub_qgis`: the QGIS plugin, organised by feature (`browser/`, `edit/`,
  `offline/`, `ui/`).

See [docs/development.md](docs/development.md) for the layout, setup, tests,
headless QGIS checks and distribution, and
[docs/testing-playbook.md](docs/testing-playbook.md) for the manual tests.
Changes are listed in [CHANGELOG.md](CHANGELOG.md); versions follow GeoHub's
(see [docs/VERSIONING.md](docs/VERSIONING.md)).
