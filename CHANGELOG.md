# Changelog

All notable changes to the GeoHub QGIS plugin are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow GeoHub's (see [docs/VERSIONING.md](docs/VERSIONING.md)).

## [Unreleased]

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

[Unreleased]: https://github.com/suhendra0812/geohub-qgis/compare/v0.7.0...HEAD
[0.7.0]: https://github.com/suhendra0812/geohub-qgis/releases/tag/v0.7.0
[0.1.0]: https://github.com/suhendra0812/geohub-qgis/commit/75b4867
