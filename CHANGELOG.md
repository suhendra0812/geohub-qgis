# Changelog

## [Unreleased]

### Changed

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
