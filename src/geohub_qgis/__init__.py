"""GeoHub QGIS plugin entry point.

QGIS loads a plugin by importing the package directory and calling
``classFactory(iface)``, which must return the plugin instance.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path

_CLIENT = "geohub_client"


def _purge_client_modules() -> None:
    """Drop the client alias and the vendored package from ``sys.modules``.

    QGIS removes on unload only the modules its import hook saw; the entries
    injected below are never seen, so without this a plugin upgrade or reload
    would keep serving the previous version's client.
    """
    vendor = __name__ + "._vendor"
    for key in [
        k
        for k in sys.modules
        if k == _CLIENT or k.startswith(_CLIENT + ".") or k == vendor or k.startswith(vendor + ".")
    ]:
        del sys.modules[key]


def _install_vendored_client() -> None:
    """Alias the vendored ``geohub_client`` (zip builds) to its canonical name.

    ``scripts/make_zip.py`` ships the client under ``_vendor/geohub_client``.
    Its modules import each other absolutely (``from geohub_client.x import``),
    so ``sys.modules["geohub_client"]`` must point at the vendored copy before
    anything imports it. In a source checkout there is no ``_vendor`` and the
    ``src/`` copy is used as is.
    """
    vendor_name = __name__ + "._vendor." + _CLIENT
    vendor_dir = Path(__file__).resolve().parent / "_vendor" / _CLIENT
    if not (vendor_dir / "__init__.py").is_file():
        return
    _purge_client_modules()
    spec = importlib.util.find_spec(vendor_name)
    if spec is None or spec.loader is None:
        raise ImportError(f"Vendored client is not importable: {vendor_name}")
    module = importlib.util.module_from_spec(spec)
    # Both names before executing: the package's own __init__ imports
    # ``geohub_client.client``, which must already resolve through the alias.
    sys.modules[vendor_name] = module
    sys.modules[_CLIENT] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        _purge_client_modules()
        raise
    vendor_pkg = importlib.import_module(__name__ + "._vendor")
    vendor_pkg.geohub_client = module  # type: ignore[attr-defined]


_install_vendored_client()


def classFactory(iface):  # type: ignore[no-untyped-def]  # noqa: N802 - name required by QGIS
    from qgis.core import QgsApplication

    from .i18n import set_language

    set_language(QgsApplication.locale())  # before .plugin: module-level labels are built on import
    from .plugin import GeoHubPlugin

    return GeoHubPlugin(iface)
