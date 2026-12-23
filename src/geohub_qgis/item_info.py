"""Labels and edits for portal items, shared by the search dock and the item dialogs. Pure, no QGIS imports."""

from __future__ import annotations

from typing import Any

from .i18n import tx

Asset = dict[str, Any]

TYPE_LABELS = {
    "dataset": "Dataset",
    "raster": "Raster",
    "map": tx("Peta", 'Map'),
    "app": tx("Aplikasi", 'App'),
    "form": tx("Formulir", 'Form'),
    "service": tx("Layanan eksternal", 'External service'),
    "tile": tx("Layanan tile", 'Tile service'),
    "file": tx("Berkas", 'File'),
    "datasource": "Database",
}
ACCESS_LABELS = {"private": tx("Privat", 'Private'), "org": tx("Organisasi", 'Organization'), "public": tx("Publik", 'Public')}
PERMISSION_LABELS = {"view": tx("Lihat", 'View'), "edit": "Edit", "manage": tx("Kelola", 'Manage')}
PERMISSIONS = tuple(PERMISSION_LABELS)  # weakest first
PRINCIPAL_LABELS = {"user": tx("Pengguna", 'User'), "team": tx("Tim", 'Team')}


def title_of(asset: Asset) -> str:
    return (asset.get("title") or "").strip() or str(asset.get("id", ""))


def type_label(asset: Asset) -> str:
    kind = asset.get("type", "")
    if kind == "dataset" and is_table(asset):
        return tx("Tabel", 'Table')
    return TYPE_LABELS.get(kind, kind or "?")


def access_label(asset: Asset) -> str:
    label = ACCESS_LABELS.get(asset.get("access", ""), asset.get("access") or "?")
    return tx(f"{label}, dibagikan", f"{label}, shared") if asset.get("shared") else label


def summary_line(asset: Asset) -> str:
    """One line for a search result: type, owner and access."""
    owner = asset.get("owner") or asset.get("owner_username") or "?"
    return f"{type_label(asset)} · {owner} · {access_label(asset)}"


def is_table(asset: Asset) -> bool:
    config = asset.get("config") or {}
    return config.get("kind") == "table" or config.get("geometry_type") == "none"


def can_add_to_map(asset: Asset) -> bool:
    """A dataset with geometry: addable as an OGC layer (tables are not served over OGC)."""
    return asset.get("type") == "dataset" and not is_table(asset)


def is_map(asset: Asset) -> bool:
    """A Map Studio map: it opens in QGIS as a layer group rather than as one layer."""
    return asset.get("type") == "map"


def can_clone(asset: Asset) -> bool:
    return asset.get("type") == "dataset"


def permission_at_least(asset: Asset, needed: str) -> bool:
    have = asset.get("permission", "")
    return have in PERMISSIONS and PERMISSIONS.index(have) >= PERMISSIONS.index(needed)


def parse_tags(text: str) -> list[str]:
    """Comma-separated tags: trimmed, empty ones dropped, duplicates removed (first kept)."""
    seen: dict[str, None] = {}
    for tag in text.split(","):
        tag = tag.strip()
        if tag and tag.lower() not in {t.lower() for t in seen}:
            seen[tag] = None
    return list(seen)


def changed_fields(asset: Asset, title: str, description: str, tags: list[str]) -> dict[str, Any]:
    """The fields of an item edit that differ from ``asset`` (empty: nothing to save).

    Raises ValueError for an empty title, which the portal refuses.
    """
    title = title.strip()
    if not title:
        raise ValueError(tx("Judul tidak boleh kosong.", 'The title cannot be empty.'))
    out: dict[str, Any] = {}
    if title != (asset.get("title") or ""):
        out["title"] = title
    if description.strip() != (asset.get("description") or "").strip():
        out["description"] = description.strip()
    if tags != list(asset.get("tags") or []):
        out["tags"] = tags
    return out


def format_extent(extent: Any) -> str:
    """``[minx, miny, maxx, maxy]`` in WGS 84 as text, or ``-``."""
    if not isinstance(extent, (list, tuple)) or len(extent) != 4:
        return "-"
    try:
        values = [float(v) for v in extent]
    except (TypeError, ValueError):
        return "-"
    return ", ".join(f"{v:.5f}" for v in values)


def format_count(value: Any) -> str:
    return f"{value:,}".replace(",", ".") if isinstance(value, int) else "-"


def share_label(share: dict[str, Any]) -> str:
    kind = PRINCIPAL_LABELS.get(share.get("principal_type", ""), share.get("principal_type", "?"))
    name = share.get("principal_name") or share.get("principal_id", "?")
    permission = PERMISSION_LABELS.get(share.get("permission", ""), share.get("permission", "?"))
    expires = tx(f", sampai {str(share['expires_at'])[:10]}", f", until {str(share['expires_at'])[:10]}") if share.get("expires_at") else ""
    return f"{kind}: {name} ({permission}{expires})"
