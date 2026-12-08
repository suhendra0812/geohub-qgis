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
