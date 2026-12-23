# Changelog

All notable changes to the GeoHub QGIS plugin are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions are the plugin's own (see [docs/VERSIONING.md](docs/VERSIONING.md)).

## [Unreleased]

## [0.11.0] - 2026-12-23

Needs GeoHub 0.6.0 or newer; tested against GeoHub 0.13.0.

### Changed

- The interface follows the QGIS language: Indonesian for an Indonesian
  locale, English for any other (it was Indonesian only). Restart QGIS or
  reload the plugin after changing the language.

## [0.10.0] - 2026-12-22

Needs GeoHub 0.6.0 or newer; tested against GeoHub 0.13.0.

### Fixed

- The Layers panel context menu showed one "GeoHub" submenu per action; there
  is now a single *GeoHub* submenu, also on vector tile layers.

### Added

- Map Studio maps open in QGIS: a *Peta* node in the Browser and the search
  dock (*Buka peta*) add the map's basemap, layers and styles as one layer
  group and zoom to its saved view. Hosted datasets open as vector tiles or
  feature layers, embedded GeoJSON as files next to the clones, XYZ/WMS/WMTS/WFS
  services as services. Single, unique-value and graduated symbology, labels,
  opacity and visibility carry over; filters, hosted rasters and live layers
  are listed as not applied.
- *Simpan proyek sebagai peta GeoHub…* saves the project as a new map:
  GeoHub layers are referenced, other vector layers up to 5,000 features are
  embedded, a recognised XYZ basemap (OpenStreetMap, ESRI, OpenTopoMap) is kept,
  and the canvas view is stored. What could not be carried over is listed.
- `GeoHubClient.create_asset` takes `asset_type`.

## [0.9.0] - 2026-12-21

Needs GeoHub 0.6.0 or newer; tested against GeoHub 0.13.0.

### Added

- Large datasets (50,000 features or more) are added as vector tiles
  (`/api/tiles`): fast at any size, display only. Smaller ones are still
  read-only feature layers. *Tambahkan sebagai vector tile* / *layer fitur*
  adds the other form from the Browser, the search dock and the Layers panel.
- *Publikasikan layer ke GeoHub…*: upload any vector layer as a new dataset
  (reprojected to EPSG:4326, Z/M dropped, columns mapped, optional selected
  features only) in the background, from the GeoHub menu, a layer's context
  menu, or by dragging layers onto *Konten Saya*.
- Processing toolbox provider *GeoHub* with *Clone dataset*, *Kirim edit* and
  *Ambil data terbaru*; usable in batch runs and the model designer.

### Changed

- Tables are recognised by `geometry_type: none` as well as `kind: table`.

## [0.8.0] - 2026-12-21

Needs GeoHub 0.6.0 or newer; tested against GeoHub 0.13.0. The sync, OGC and
API-key endpoints the plugin uses did not change between GeoHub 0.7.0 and 0.13.0.

### Added

- MIT license, the same as GeoHub.
- *Cari di GeoHub* dock: search portal content by keyword and type, then add a
  dataset to the map, clone it, open its properties or open it in the portal.
- *Properti…* dialog: an item's details, with title, description, tags and
  favourite editable.
- *Berbagi…* dialog: access level (private, organisation, public) and shares
  with teams.
- Browser buckets *Favorit* and *Publik*; *Organisasi* now lists only
  organisation-wide items.
- *Keluar* / *Masuk…* on a connection. Signing in again, or opening a project
  saved with an old key, points the project's GeoHub layers at the current key.
- Layers panel context menu on GeoHub OGC layers and clones: *Properti item
  GeoHub…*, *Berbagi…*, *Buka di portal*, and *Clone untuk edit…* for OGC
  layers.
- Logging to the *GeoHub* tab of the Log Messages panel, and an opt-in freeze
  watch (`GEOHUB_FREEZE_WATCH=1`) that records the GUI thread's stack when
  QGIS stops responding.
- `scripts/qgis_smoke.py` checks the plugin against a real QGIS install;
  `scripts/untested_audit.py` (run in CI) fails on a public class nothing
  exercises.

### Changed

- The plugin is versioned on its own and states the GeoHub versions it supports
  (docs/VERSIONING.md); it no longer takes GeoHub's number.
- *Buka di portal* opens the item's page in the Catalogue
  (`/catalogue/item/<id>`; GeoHub renamed Workspace to Catalogue in 0.12.0).
- Item type names follow GeoHub: *Layanan eksternal* (external service),
  *Layanan tile*, *Database* (was *Sumber data*), and the new *Raster* type.
- The plugin author is Suhendra (was a company name).

## [0.7.0] - 2026-12-10

Built and tested against GeoHub 0.7.0.

### Added

- Versioning that follows GeoHub: `scripts/bump_version.py`, a release workflow
  that publishes the plugin zip on `v*` tags, and a test that the plugin and
  client versions match.

### Changed

- The version jumps from 0.1.0 to 0.7.0 to line up with GeoHub.

- Repository renamed to `geohub-qgis` and reorganised into a `src/` layout:
  the REST client is a separate stdlib-only package (`geohub_client`) vendored
  into the plugin zip, and the plugin is organised by feature (`browser/`,
  `edit/`, `offline/`, `ui/`).
- The plugin zip is built by `scripts/make_zip.py` (was `build_zip.py`);
  `scripts/install_local.py` installs a checkout into a QGIS profile.

### Removed

- The plugin repository template (`plugins.xml.template`): the plugin is
  distributed as a zip only, and the GeoHub web image no longer packages it.

## [0.1.0] - 2026-12-03

### Added

- Connections with the API key stored in the QGIS Auth Manager.
- Browser panel: *Konten Saya*, *Dibagikan ke saya*, *Organisasi*; datasets
  open as OGC API Features layers.
- *Clone untuk edit…* into a GeoPackage, *Kirim edit*, *Ambil terbaru*,
  *Konflik…* and *Clone ulang*.

[Unreleased]: https://github.com/suhendra0812/geohub-qgis/compare/v0.11.0...HEAD
[0.11.0]: https://github.com/suhendra0812/geohub-qgis/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/suhendra0812/geohub-qgis/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/suhendra0812/geohub-qgis/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/suhendra0812/geohub-qgis/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/suhendra0812/geohub-qgis/releases/tag/v0.7.0
[0.1.0]: https://github.com/suhendra0812/geohub-qgis/commit/75b4867
