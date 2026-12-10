# Versioning

The plugin follows the version of [GeoHub](https://github.com/suhendra0812/geohub)
(see its `docs/VERSIONING.md`): [Semantic Versioning](https://semver.org/) in its
`0.x` form, with no pre-release labels (no `-alpha` or `-beta`).

## Numbering

`MAJOR.MINOR` is the GeoHub version the plugin is built and tested against.
Plugin X.Y.* works with GeoHub X.Y.*; the patch number is the plugin's own.

| Change | Bump | Example |
|---|---|---|
| A new GeoHub milestone the plugin follows | minor, to GeoHub's | 0.7.x → 0.8.0 |
| Plugin-only fixes, no new behaviour | patch | 0.7.0 → 0.7.1 |
| GeoHub 1.0.0 | major | 0.x → 1.0.0 |

A GeoHub patch release needs no plugin release. When GeoHub moves to a new
minor version, release the plugin with that version even if the plugin did not
change, so users can match the two at a glance.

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

0.1.0 was the first plugin version and was never tagged. The next version jumps
to 0.7.0 to line up with GeoHub 0.7.0, the first GeoHub release that no longer
bundles the plugin.
