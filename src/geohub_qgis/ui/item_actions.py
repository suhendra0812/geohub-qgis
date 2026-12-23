"""What can be done with one portal item, wherever it was picked (Browser, search dock, Layers panel)."""

from __future__ import annotations

from collections.abc import Callable

from ..browser.items import add_dataset_to_map
from ..i18n import tx
from ..item_info import is_map, title_of
from ..layer_source import prefer_tiles
from ..settings import Connection
from .common import open_in_portal


class ItemActions:
    """The item actions, bound to the QGIS interface.

    ``clone`` is injected (the plugin passes ``start_clone``) so this module
    does not pull in the clone machinery; ``refresh_browser`` reloads the
    GeoHub Browser tree after an edit that changes listings.
    """

    def __init__(
        self,
        iface,
        clone: Callable[[object, Connection, dict], None],
        refresh_browser: Callable[[], None] = lambda: None,
    ):
        self.iface = iface
        self._clone = clone
        self.refresh_browser = refresh_browser

    def open_map(self, connection: Connection, asset: dict) -> None:
        """Open a Map Studio map: its basemap, layers and styles as a group, zoomed to its saved view."""
        from ..maps.opener import build_map, fetch_map
        from ..network import make_client
        from .common import error_text, run_in_background

        bar = self.iface.messageBar()
        client = make_client(connection.base_url, connection.authcfg)
        bar.pushInfo("GeoHub", tx(f'Membuka peta "{title_of(asset)}"…', f"Opening map \"{title_of(asset)}\"…"))

        def done(fetched, error) -> None:
            if error is not None or fetched is None:
                bar.pushCritical("GeoHub", tx(f"Peta tidak bisa dibuka: {error_text(error)}", f"The map could not be opened: {error_text(error)}"))
                return
            opened = build_map(fetched, connection, asset["id"], self.iface.mapCanvas())
            text = tx(f'Peta "{opened.group_name}" dibuka: {opened.added} layer.', f"Map \"{opened.group_name}\" opened: {opened.added} layers.")
            if opened.notes:
                bar.pushWarning("GeoHub", text + " Perhatian: " + "; ".join(opened.notes))
            else:
                bar.pushSuccess("GeoHub", text)

        run_in_background(tx(f"GeoHub: buka peta {title_of(asset)}", f"GeoHub: open map {title_of(asset)}"), lambda: fetch_map(client, asset["id"]), done)

    def add_to_map(self, connection: Connection, asset: dict, tiles: bool | None = None) -> None:
        """Add a dataset; ``tiles`` None picks vector tiles for large datasets, else feature layers.

        A map asset opens as a whole map instead.
        """
        if is_map(asset):
            self.open_map(connection, asset)
            return
        if add_dataset_to_map(connection, asset, tiles) is None:
            where = "/api/tiles" if tiles or (tiles is None and prefer_tiles(asset)) else "/ogc"
            self.iface.messageBar().pushCritical(
                "GeoHub", tx(f'Layer "{title_of(asset)}" tidak dapat dimuat dari {connection.base_url}{where}.', f"Layer \"{title_of(asset)}\" could not be loaded from {connection.base_url}{where}.")
            )

    def clone(self, connection: Connection, asset: dict) -> None:
        self._clone(self.iface, connection, asset)

    def properties(self, connection: Connection, asset_id: str) -> None:
        from .item_properties_dialog import ItemPropertiesDialog

        dialog = ItemPropertiesDialog(connection, asset_id, self, self.iface.mainWindow())
        dialog.exec()
        if dialog.saved:
            self.refresh_browser()

    def sharing(self, connection: Connection, asset_id: str) -> None:
        from .sharing_dialog import SharingDialog

        dialog = SharingDialog(connection, asset_id, self.iface.mainWindow())
        dialog.exec()
        if dialog.saved:
            self.refresh_browser()

    def open_in_portal(self, connection: Connection, asset_id: str) -> None:
        open_in_portal(connection.base_url, asset_id)
