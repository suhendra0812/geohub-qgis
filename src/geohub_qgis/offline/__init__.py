"""Offline clones: a dataset copied into a local GeoPackage for editing.

Pure logic (no QGIS imports, unit-tested in tests/plugin):
  - geometry.py: geometry families and type restoration
  - schema.py: field specs from the dataset schema
  - layout.py: GeoPackage layout (layer names, columns, value encoding)
  - reclone.py: carrying pending edits over into a fresh clone

QGIS side:
  - clone.py: writing and reading the clone GeoPackage, ``CloneTask``
"""
