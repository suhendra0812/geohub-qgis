"""Which datasets each Browser bucket lists. Pure, no QGIS imports.

GET /api/assets returns everything the caller can see. *Konten Saya*,
*Dibagikan ke saya* and *Favorit* are server-side filters; *Organisasi* and
*Publik* are split client-side by ``access``, leaving out the caller's own.
"""

from __future__ import annotations

from typing import Any

from ..i18n import tx

Asset = dict[str, Any]

# (path segment, label, server filters) for the server-filtered buckets.
SERVER_BUCKETS: tuple[tuple[str, str, dict[str, Any]], ...] = (
    ("shared", tx("Dibagikan ke saya", 'Shared with me'), {"shared_with_me": True}),
    ("favorites", tx("Favorit", 'Favorites'), {"favorites": True}),
)

# (path segment, label, access value) for the buckets split client-side.
ACCESS_BUCKETS: tuple[tuple[str, str, str], ...] = (
    ("org", tx("Organisasi", 'Organization'), "org"),
    ("public", tx("Publik", 'Public'), "public"),
)


def others_with_access(assets: list[Asset], access: str, me_id: str | None) -> list[Asset]:
    """Assets with ``access`` that the caller (``me_id``) does not own."""
    return [a for a in assets if a.get("access") == access and (me_id is None or a.get("owner_id") != me_id)]


def sort_by_title(assets: list[Asset]) -> list[Asset]:
    return sorted(assets, key=lambda a: ((a.get("title") or "").lower(), a.get("id") or ""))
