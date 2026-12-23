# GeoHub QGIS plugin

Edit GeoHub layers directly from QGIS and push changes back with conflict detection.

- Browse GeoHub datasets in the QGIS Browser panel (*Konten Saya*, *Dibagikan
  ke saya*, *Favorit*, *Organisasi*, *Publik*) and view them as OGC API
  Features layers; search portal content from the *Cari di GeoHub* dock.
- See and edit an item's title, description, tags and favourite, and share it
  (private, organisation, public, or with teams), from the Browser, the search
  dock or the Layers panel context menu.
- Big datasets open as vector tiles; any vector layer can be published to
  GeoHub as a new dataset (menu, layer context menu, or drag onto *Konten Saya*).
- Open a Map Studio map as a layer group in QGIS, or save the QGIS project
  as a new map (layers, styles and view).
- The interface is in Indonesian or English, following the QGIS language.
- Run clone, push and pull from the Processing toolbox (*GeoHub* group), also
  in batch or in models.
- Sign out of a connection and back in; GeoHub layers in the project switch to
  the new API key.
- Clone a dataset into a local GeoPackage, edit it, then push the edits back
  through the GeoHub sync API; pull server changes and resolve conflicts.
- Needs GeoHub 0.6.0 or newer (tested against 0.13.0).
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
Changes are listed in [CHANGELOG.md](CHANGELOG.md); the plugin has its own
version (see [docs/VERSIONING.md](docs/VERSIONING.md)).

## License

[MIT](LICENSE), the same as GeoHub.
