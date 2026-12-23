# Versioning

The plugin has its own version, independent of GeoHub's:
[Semantic Versioning](https://semver.org/) in its `0.x` form, with no
pre-release labels (no `-alpha` or `-beta`). Which GeoHub versions it works
with is a separate, stated range (see *Compatibility*).

## Numbering

| Change | Bump | Example |
|---|---|---|
| New plugin feature, or a change in behaviour | minor | 0.8.0 → 0.9.0 |
| Fixes only, no new behaviour | patch | 0.8.0 → 0.8.1 |
| First release that commits to stable behaviour | major | 0.x → 1.0.0 |

While the major version is 0, a minor version may change behaviour or require a
manual step; its CHANGELOG entry says so under **Changed** or **Removed**.

Why not follow GeoHub's number: the plugin depends only on GeoHub's API (sync,
OGC features, API keys, items), which changed far less often than GeoHub
releases. Plugin releases are also driven by QGIS (new versions, API changes)
and by plugin features, so tying the two would force empty releases.

## Compatibility

The plugin states the GeoHub versions it supports:

- **Minimum:** the oldest GeoHub that has every endpoint the plugin calls.
  Today that is **GeoHub 0.6.0**, the first release with the OGC API Features
  endpoints (`/ogc`); the sync, API-key, sharing, team and favourite endpoints
  were already there.
- **Tested against:** the newest GeoHub release the plugin was checked with,
  named in each CHANGELOG entry.

| Plugin | GeoHub (minimum) | Tested with |
|---|---|---|
| 0.11.0 | 0.6.0 | 0.13.0 |
| 0.10.0 | 0.6.0 | 0.13.0 |
| 0.9.0 | 0.6.0 | 0.13.0 |
| 0.8.0 | 0.6.0 | 0.13.0 |
| 0.7.0 | 0.6.0 | 0.7.0 |

When a GeoHub release changes an endpoint the plugin uses, the plugin's next
release adapts to it and raises the minimum if the old behaviour is gone. Add a
row to the table and note it in the CHANGELOG. GeoHub's own `CHANGELOG.md`
lists such changes; a GeoHub release that changes none needs no plugin release.

## Where the version lives

| Place | Role |
|---|---|
| `src/geohub_qgis/metadata.txt` → `version=` | Plugin version, shown by the QGIS Plugin Manager and used in the zip name |
| `src/geohub_client/_version.py` → `__version__` | Client version, read by `pyproject.toml` |
| Git tag `vX.Y.Z` on `main` | The release itself |

The two versions are always equal. A test (`tests/packaging/test_version.py`)
fails when they differ, when the version has a pre-release label, or when
`CHANGELOG.md` has no section for it.

## Publishing a version

1. Move the entries under `## [Unreleased]` in `CHANGELOG.md` into a new
   `## [X.Y.Z] - YYYY-MM-DD` section, and update the compare links at the bottom.
   State the minimum and tested GeoHub versions at the top of the section.
2. Run the bump script. It sets both versions and refuses a version without a
   CHANGELOG section:
   ```sh
   python scripts/bump_version.py X.Y.Z
   ```
3. Commit as `chore: release X.Y.Z`, open a PR, and merge it once CI is green.
4. Tag the merge commit on `main` and push the tag:
   ```sh
   git switch main && git pull
   git tag -a vX.Y.Z -m "GeoHub QGIS X.Y.Z"
   git push origin vX.Y.Z
   ```
5. The `Release` workflow (`.github/workflows/release.yml`):
   - checks that the tag matches both versions;
   - builds `geohub_qgis-X.Y.Z.zip`;
   - creates the GitHub Release with that zip and that version's CHANGELOG
     section as its notes.

Users download the zip from the release and install it with *Plugins > Manage
and Install Plugins > Install from ZIP*.

## History

0.1.0 was the first plugin version and was never tagged. 0.7.0, the first
tagged release, was numbered to match GeoHub 0.7.0. From 0.8.0 the plugin
versions independently, so the next release after 0.7.0 is 0.8.0 even though
GeoHub is at 0.13.0.
