"""Edit flows: detect local changes, push them, pull server changes and resolve conflicts.

Pure logic (no QGIS imports, unit-tested in tests/plugin):
  - changes.py: local rows, baselines and change detection
  - push.py: push ops, batching and outcome classification
  - pull.py: merge plan for incoming server changes
  - conflicts.py: server copies of conflicting rows, "keep mine" baselines

QGIS side:
  - sync.py: push / pull / resolve / re-clone against a clone GeoPackage, and ``SyncTask``
"""
