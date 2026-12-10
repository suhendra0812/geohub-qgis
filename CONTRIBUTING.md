# Contributing

1. Branch from `main`.
2. Keep the boundaries in [docs/development.md](docs/development.md): the
   client and the pure modules stay free of `qgis`/`osgeo` imports, Qt comes
   only from `qgis.PyQt`, and nothing outside the standard library and QGIS is
   added as a runtime dependency.
3. Put logic that does not need QGIS in a pure module and test it in
   `tests/plugin` or `tests/client`.
4. Before opening a pull request:

   ```
   python -m ruff check src tests scripts
   python -m mypy
   python -m pytest
   python scripts/make_zip.py
   ```

   For changes to the QGIS side, also run the relevant headless check in
   `scripts/` and the matching steps of
   [docs/testing-playbook.md](docs/testing-playbook.md).
5. Add a line under *Unreleased* in `CHANGELOG.md` for user-visible changes.
