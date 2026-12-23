"""Clone a GeoHub dataset to a local GeoPackage and read/write its rows.

GeoPackage layout (see README / design spec, *Clone*):

- one layer per geometry family present (``<title>_titik``, ``_garis``,
  ``_area``, ``_tanpa_geometri``), Multi* geometry types, EPSG:4326;
- system columns ``geohub_id``, ``geohub_version``, ``geohub_geomtype``
  (hidden and read-only in the form);
- ``geohub_baseline`` (state at clone/pull time), ``geohub_meta`` (key/value)
  and ``geohub_conflicts`` tables. These are plain SQLite tables, not
  registered in ``gpkg_contents``, so QGIS does not offer them as layers.

Rows are written and read with OGR; baselines are always computed from rows
read back from the file, i.e. the same representation ``read_rows`` returns
later, so an untouched clone has no detected changes. The form configuration
(aliases, constraints, widgets) is stored as each layer's default style in the
GeoPackage, so it also applies when the file is opened by hand.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone

from osgeo import gdal, ogr, osr
from qgis.core import (
    Qgis,
    QgsApplication,
    QgsDefaultValue,
    QgsEditorWidgetSetup,
    QgsExpression,
    QgsFeedback,
    QgsFieldConstraints,
    QgsMapLayer,
    QgsProject,
    QgsReadWriteContext,
    QgsTask,
    QgsVectorLayer,
)
from qgis.PyQt.QtXml import QDomDocument

from geohub_client import GeoHubClient

from ..edit.changes import Baseline, LocalRow, row_hash
from ..i18n import tx
from ..network import make_client
from ..qgis_compat import save_default_style
from ..settings import Connection
from .geometry import family, to_multi
from .layout import (
    FAMILY_ORDER,
    GEOHUB_GEOMTYPE,
    GEOHUB_ID,
    GEOHUB_VERSION,
    GEOMETRY_COLUMN,
    SYSTEM_COLUMNS,
    cell_value,
    format_date,
    format_datetime,
    layer_name,
    layer_types,
    readonly_fields,
    safe_file_stem,
    split_by_family,
    usable_specs,
    value_map,
    value_range,
)
from .schema import FieldSpec, field_specs

PULL_PAGE = 5000
STYLE_NAME = "geohub"
# Custom layer property: path of the clone GeoPackage. Informational only (kept
# current by ``layer_clone_path``); a clone is recognised from the layer source.
CLONE_PROPERTY = "geohub/clone"

_OGR_GEOM = {
    "point": ogr.wkbMultiPoint,
    "line": ogr.wkbMultiLineString,
    "polygon": ogr.wkbMultiPolygon,
    "none": ogr.wkbNone,
}
_GPKG_FAMILY = {
    "POINT": "point", "MULTIPOINT": "point",
    "LINESTRING": "line", "MULTILINESTRING": "line",
    "POLYGON": "polygon", "MULTIPOLYGON": "polygon",
}  # fmt: skip

BASELINE_DDL = "CREATE TABLE IF NOT EXISTS geohub_baseline (geohub_id TEXT PRIMARY KEY, version INT, hash TEXT, props TEXT)"
META_DDL = "CREATE TABLE IF NOT EXISTS geohub_meta (key TEXT PRIMARY KEY, value TEXT)"
CONFLICTS_DDL = (
    "CREATE TABLE IF NOT EXISTS geohub_conflicts (geohub_id TEXT PRIMARY KEY, server TEXT, "
    "source TEXT CHECK (source IN ('push', 'pull')))"
)


@contextmanager
def _gdal_exceptions():
    """GDAL/OGR/OSR errors raise inside the block, without changing the global GDAL setting."""
    with gdal.ExceptionMgr(useExceptions=True), ogr.ExceptionMgr(useExceptions=True), osr.ExceptionMgr(useExceptions=True):
        yield


class CloneCanceled(Exception):
    pass


@dataclass
class CloneInfo:
    path: str
    asset_id: str
    layers: dict[str, str]  # family -> gpkg layer name
    skipped: int = 0  # GeometryCollection rows not cloned
    dropped: list[str] = field(default_factory=list)  # properties not cloned (name clashes)


@dataclass
class CloneMeta:
    portal_url: str
    connection: str
    asset_id: str
    title: str
    cursor: int
    can_write: bool
    imported: bool
    fields: list[str] | None
    readonly_fields: list[str]
    layer_types: dict[str, str]
    cloned_at: str


def default_clone_folder() -> str:
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "GeoHub")


# ---------------------------------------------------------------- clone


def clone_dataset(
    client: GeoHubClient, conn: Connection, asset_id: str, folder: str, feedback: QgsFeedback
) -> CloneInfo:
    """Pull the whole dataset and write it to a new GeoPackage in ``folder``."""
    asset = client.asset(asset_id)
    config = asset.get("config") or {}
    pulled = _pull_all(client, asset_id, feedback)
    title = (pulled["title"] or asset.get("title") or asset_id).strip() or asset_id
    features = pulled["features"]

    groups, skipped = split_by_family(features)
    specs = field_specs(config.get("schema") or [], pulled["fields"], (f.get("properties") or {} for f in features))
    specs, dropped = usable_specs(specs)
    types = layer_types(groups)
    if not groups:
        fam = family(config.get("geometry_type"))
        fam = fam if config.get("kind") != "table" and fam not in ("none", "collection") else "none"
        groups = {fam: []}
        if fam != "none":
            types[fam] = config["geometry_type"]

    os.makedirs(folder, exist_ok=True)
    path = _unique_path(folder, safe_file_stem(title, asset_id))
    try:
        layers = {fam: layer_name(title, fam) for fam in groups}
        with _gdal_exceptions():
            ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
            try:
                for fam, name in layers.items():
                    _create_layer(ds, name, fam, specs)
            finally:
                ds = None
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(BASELINE_DDL)
            db.execute(META_DDL)
            db.execute(CONFLICTS_DDL)
            _put_meta(
                db,
                {
                    "portal_url": conn.base_url,
                    "connection": conn.name,
                    "asset_id": asset_id,
                    "title": title,
                    "cursor": str(pulled["cursor"]),
                    "can_write": _bool_text(pulled["can_write"]),
                    "imported": _bool_text("import" in config),
                    "fields": json.dumps(pulled["fields"]),
                    "readonly_fields": json.dumps(readonly_fields(specs)),
                    "layer_types": json.dumps(types),
                    "cloned_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                },
            )
        _check(feedback, 60)
        kept = [f for feats in groups.values() for f in feats]
        write_rows(path, kept, [], pulled["versions"])
        _check(feedback, 90)
        for name in layers.values():
            _apply_form_config(path, name, specs)
        feedback.setProgress(100)
    except BaseException:
        _remove_gpkg(path)
        raise
    return CloneInfo(path, asset_id, layers, skipped, dropped)


def _pull_all(client: GeoHubClient, asset_id: str, feedback: QgsFeedback) -> dict:
    """All live features (in server order) with their versions, and the pull metadata."""
    rows: dict[str, dict] = {}
    versions: dict[str, int] = {}
    cursor = 0
    first: dict | None = None
    while True:
        if feedback.isCanceled():
            raise CloneCanceled()
        page = client.pull(asset_id, cursor, PULL_PAGE)
        first = first or page
        for change in page["changes"]:
            gid = str(change["id"])
            if change.get("deleted"):
                rows.pop(gid, None)
                versions.pop(gid, None)
            else:
                feature = dict(change["feature"])
                feature["id"] = gid
                rows[gid] = feature
                versions[gid] = int(change["version"])
        cursor = int(page["cursor"])
        feedback.setProgress(min(55.0, feedback.progress() + 5))
        if not page.get("has_more"):
            break
    return {
        "features": list(rows.values()),
        "versions": versions,
        "cursor": cursor,
        "can_write": bool(first.get("can_write")),
        "fields": first.get("fields"),
        "title": page.get("title") or first.get("title") or "",
    }


def _check(feedback: QgsFeedback, progress: float) -> None:
    if feedback.isCanceled():
        raise CloneCanceled()
    feedback.setProgress(progress)


def _unique_path(folder: str, stem: str) -> str:
    path = os.path.join(folder, f"{stem}.gpkg")
    n = 2
    while os.path.exists(path):
        path = os.path.join(folder, f"{stem} ({n}).gpkg")
        n += 1
    return path


def _remove_gpkg(path: str) -> None:
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            os.remove(path + suffix)
        except OSError:
            pass


def _bool_text(value: bool) -> str:
    return "true" if value else "false"


# ---------------------------------------------------------------- layers

_OGR_TYPE = {
    "text": (ogr.OFTString, ogr.OFSTNone),
    "integer": (ogr.OFTInteger64, ogr.OFSTNone),
    "decimal": (ogr.OFTReal, ogr.OFSTNone),
    "boolean": (ogr.OFTInteger, ogr.OFSTBoolean),
    "date": (ogr.OFTDate, ogr.OFSTNone),
    "datetime": (ogr.OFTDateTime, ogr.OFSTNone),
}


def _create_layer(ds, name: str, fam: str, specs: list[FieldSpec]):
    srs = None
    if fam != "none":
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(4326)
        srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    options = ["FID=fid"] + ([f"GEOMETRY_NAME={GEOMETRY_COLUMN}"] if fam != "none" else [])
    layer = ds.CreateLayer(name, srs, _OGR_GEOM[fam], options)
    columns = [(GEOHUB_ID, "text"), (GEOHUB_VERSION, "integer"), (GEOHUB_GEOMTYPE, "text")]
    columns += [(s.name, s.kind) for s in specs]
    for column, kind in columns:
        ogr_type, subtype = _OGR_TYPE[kind]
        defn = ogr.FieldDefn(column, ogr_type)
        defn.SetSubType(subtype)
        layer.CreateField(defn)
    quoted = name.replace('"', '""')
    ds.ExecuteSQL(f'CREATE UNIQUE INDEX "{quoted}_geohub_id" ON "{quoted}" ({GEOHUB_ID})')
    return layer


def _column_kinds(layer) -> dict[str, str]:
    defn = layer.GetLayerDefn()
    kinds: dict[str, str] = {}
    for i in range(defn.GetFieldCount()):
        field = defn.GetFieldDefn(i)
        t = field.GetType()
        if t == ogr.OFTInteger and field.GetSubType() == ogr.OFSTBoolean:
            kind = "boolean"
        elif t in (ogr.OFTInteger, ogr.OFTInteger64):
            kind = "integer"
        elif t == ogr.OFTReal:
            kind = "decimal"
        elif t == ogr.OFTDate:
            kind = "date"
        elif t == ogr.OFTDateTime:
            kind = "datetime"
        else:
            kind = "text"
        kinds[field.GetName()] = kind
    return kinds


def clone_column_kinds(path: str) -> dict[str, str]:
    """The clone's attribute columns (system columns left out) and their kinds, over all family layers."""
    kinds: dict[str, str] = {}
    with _gdal_exceptions():
        ds = ogr.Open(path, 0)
        try:
            for name in clone_layers(path).values():
                for column, kind in _column_kinds(ds.GetLayerByName(name)).items():
                    if column not in SYSTEM_COLUMNS:
                        kinds.setdefault(column, kind)
        finally:
            ds = None
    return kinds


def clone_layers(path: str) -> dict[str, str]:
    """family -> layer name of the clone layers in the GeoPackage at ``path``."""
    found: dict[str, str] = {}
    with closing(sqlite3.connect(path)) as db:
        rows = db.execute(
            "SELECT c.table_name, c.data_type, g.geometry_type_name FROM gpkg_contents c "
            "LEFT JOIN gpkg_geometry_columns g ON g.table_name = c.table_name "
            "WHERE c.data_type IN ('features', 'attributes') ORDER BY c.table_name"
        ).fetchall()
        for name, data_type, geometry_type in rows:
            columns = {r[1] for r in db.execute(f'PRAGMA table_info("{name.replace(chr(34), chr(34) * 2)}")')}
            if GEOHUB_ID not in columns:
                continue
            fam = "none" if data_type == "attributes" else _GPKG_FAMILY.get((geometry_type or "").upper())
            if fam and fam not in found:
                found[fam] = name
    return {f: found[f] for f in FAMILY_ORDER if f in found}


# ---------------------------------------------------------------- meta


def _put_meta(db: sqlite3.Connection, values: dict[str, str]) -> None:
    db.executemany("INSERT OR REPLACE INTO geohub_meta (key, value) VALUES (?, ?)", list(values.items()))


def update_meta(path: str, values: dict[str, str]) -> None:
    """Set raw ``geohub_meta`` values (strings; JSON for list/dict keys)."""
    with closing(sqlite3.connect(path)) as db, db:
        _put_meta(db, values)


def open_clone(path: str) -> CloneMeta:
    """Read ``geohub_meta``; raises ValueError if ``path`` is not a GeoHub clone."""
    if not os.path.isfile(path):
        raise ValueError(tx(f"berkas tidak ditemukan: {path}", f"file not found: {path}"))
    try:
        with closing(sqlite3.connect(path)) as db:
            meta = dict(db.execute("SELECT key, value FROM geohub_meta").fetchall())
    except sqlite3.DatabaseError as exc:
        raise ValueError(tx(f"bukan clone GeoHub: {path}", f"not a GeoHub clone: {path}")) from exc
    if "asset_id" not in meta:
        raise ValueError(tx(f"bukan clone GeoHub: {path}", f"not a GeoHub clone: {path}"))
    return CloneMeta(
        portal_url=meta.get("portal_url", ""),
        connection=meta.get("connection", ""),
        asset_id=meta["asset_id"],
        title=meta.get("title", ""),
        cursor=int(meta.get("cursor") or 0),
        can_write=meta.get("can_write") == "true",
        imported=meta.get("imported") == "true",
        fields=json.loads(meta.get("fields") or "null"),
        readonly_fields=json.loads(meta.get("readonly_fields") or "[]"),
        layer_types=json.loads(meta.get("layer_types") or "{}"),
        cloned_at=meta.get("cloned_at", ""),
    )


# ---------------------------------------------------------------- rows


def _read_row(feature, kinds: dict[str, str], layer_type: str) -> LocalRow | None:
    gid = feature.GetField(GEOHUB_ID) if feature.IsFieldSetAndNotNull(GEOHUB_ID) else None
    if not gid:
        return None
    geom = feature.GetGeometryRef()
    if geom is not None and not geom.IsEmpty():
        wkb = bytes(geom.ExportToIsoWkb())
        geometry = json.loads(geom.ExportToJson())
    else:
        wkb, geometry = None, None
    attrs = {}
    for name, kind in kinds.items():
        if name in SYSTEM_COLUMNS:
            continue
        attrs[name] = _get_value(feature, name, kind)
    geomtype = feature.GetField(GEOHUB_GEOMTYPE) if feature.IsFieldSetAndNotNull(GEOHUB_GEOMTYPE) else None
    return LocalRow(str(gid), wkb, geometry, attrs, geomtype, layer_type)


def _get_value(feature, name: str, kind: str):
    i = feature.GetFieldIndex(name)
    if not feature.IsFieldSetAndNotNull(i):
        return None
    if kind == "boolean":
        return bool(feature.GetFieldAsInteger(i))
    if kind == "integer":
        return int(feature.GetFieldAsInteger64(i))
    if kind == "decimal":
        return float(feature.GetFieldAsDouble(i))
    if kind == "date":
        y, m, d, *_ = feature.GetFieldAsDateTime(i)
        return format_date(y, m, d)
    if kind == "datetime":
        return format_datetime(*feature.GetFieldAsDateTime(i))
    return feature.GetFieldAsString(i)


def _set_value(feature, name: str, kind: str, raw) -> None:
    i = feature.GetFieldIndex(name)
    value = cell_value(kind, raw)
    if value is None:
        feature.SetFieldNull(i)
    elif kind == "boolean":
        feature.SetField(i, 1 if value else 0)
    elif kind == "integer":
        feature.SetFieldInteger64(i, value)
    elif kind == "decimal":
        feature.SetField(i, float(value))
    elif kind == "date":
        feature.SetField(i, value.year, value.month, value.day, 0, 0, 0.0, 0)
    elif kind == "datetime":
        tzflag = 100 if value.tzinfo else 0
        second = value.second + value.microsecond / 1e6
        feature.SetField(i, value.year, value.month, value.day, value.hour, value.minute, second, tzflag)
    else:
        feature.SetField(i, value)


def _baseline(row: LocalRow, version: int, readonly: set[str]) -> Baseline:
    props = {k: v for k, v in row.attrs.items() if k not in readonly}
    return Baseline(row.geohub_id, version, row_hash(row.wkb, props), props)


def read_rows(path: str) -> tuple[list[LocalRow], dict[str, Baseline]]:
    """All clone rows (every family layer) and the stored baselines."""
    meta = open_clone(path)
    layers = clone_layers(path)
    rows: list[LocalRow] = []
    with _gdal_exceptions():
        ds = ogr.Open(path, 0)
        try:
            for fam, name in layers.items():
                layer = ds.GetLayerByName(name)
                kinds = _column_kinds(layer)
                layer.ResetReading()
                for feature in layer:
                    row = _read_row(feature, kinds, meta.layer_types.get(fam, ""))
                    if row is not None:
                        rows.append(row)
        finally:
            ds = None
    baselines: dict[str, Baseline] = {}
    with closing(sqlite3.connect(path)) as db:
        for gid, version, hash_, props in db.execute("SELECT geohub_id, version, hash, props FROM geohub_baseline"):
            baselines[gid] = Baseline(gid, int(version), hash_, json.loads(props or "{}"))
    return rows, baselines


def unidentified_rows(path: str) -> int:
    """Rows without a ``geohub_id`` (e.g. its default value was cleared): ``read_rows`` skips them,
    so they are never pushed."""
    count = 0
    with _gdal_exceptions():
        ds = ogr.Open(path, 0)
        try:
            for name in clone_layers(path).values():
                layer = ds.GetLayerByName(name)
                layer.SetAttributeFilter(f"{GEOHUB_ID} IS NULL OR {GEOHUB_ID} = ''")
                count += layer.GetFeatureCount()
                layer.SetAttributeFilter(None)
        finally:
            ds = None
    return count


def write_rows(
    path: str,
    upserts: list[dict],
    deletes: list[str],
    versions: dict[str, int | None],
    baselines: bool = True,
    guard: Mapping[str, Baseline] | None = None,
    held: list[str] | None = None,
) -> list[str]:
    """Upsert GeoJSON features and delete rows by ``geohub_id``, then store baselines.

    ``upserts`` are features as in the pull response (``id``, ``geometry``,
    ``properties``); ``versions`` maps their id to the server version. A row
    whose geometry family changed moves to the other family's layer (created
    if missing). GeometryCollections are ignored. Properties without a column
    are not stored. Baselines are computed from the rows as read back; with
    ``baselines=False`` the baseline table is left alone.

    ``guard`` protects local edits saved after the caller read the rows (the
    layers may stay in edit mode while a pull runs): inside the write
    transaction, a row with a ``guard`` baseline whose current hash no longer
    matches it, or that is gone, is neither overwritten nor deleted; its id is
    appended to ``held`` instead (a row already gone is fine to delete).

    Returns the names of the layers created for new geometry families; they
    are not added to any QGIS project.
    """
    meta = open_clone(path)
    readonly = set(meta.readonly_fields)
    layers = clone_layers(path)
    new_types: dict[str, str] = {}
    new_layers: list[str] = []
    touched: dict[str, LocalRow] = {}
    removed: list[str] = []
    index = _id_index(path, layers)
    late: list[str] = []
    with _gdal_exceptions():
        ds = ogr.Open(path, 1)
        try:
            ds.StartTransaction()
            written: list[str] = []
            kinds: dict[str, dict[str, str]] = {}

            def layer_kinds(name: str) -> dict[str, str]:
                if name not in kinds:
                    kinds[name] = _column_kinds(ds.GetLayerByName(name))
                return kinds[name]

            def edited_since_read(gid: str, gone_is_edit: bool) -> bool:
                base = (guard or {}).get(gid)
                if base is None:
                    return False
                at = index.get(gid)
                current = ds.GetLayerByName(layers[at[0]]).GetFeature(at[1]) if at is not None else None
                row = _read_row(current, layer_kinds(layers[at[0]]), "") if current is not None else None
                if row is None or row.geohub_id != gid:
                    return gone_is_edit
                attrs = {k: v for k, v in row.attrs.items() if k not in readonly}
                return row_hash(row.wkb, attrs) != base.hash

            for feature in upserts:
                gid = str(feature["id"])
                if edited_since_read(gid, gone_is_edit=True):
                    late.append(gid)
                    continue
                geom = feature.get("geometry")
                gtype = geom.get("type") if geom else None
                fam = family(gtype)
                if fam == "collection":
                    continue
                if fam not in layers:
                    sibling = next(iter(layers.values()), None)
                    layers[fam] = _add_family_layer(ds, meta.title, fam, sibling)
                    new_layers.append(layers[fam])
                    if fam != "none":
                        new_types[fam] = gtype
                layer = ds.GetLayerByName(layers[fam])
                old = index.get(gid)
                if old is not None and old[0] != fam:
                    ds.GetLayerByName(layers[old[0]]).DeleteFeature(old[1])
                    old = None
                out = layer.GetFeature(old[1]) if old is not None else ogr.Feature(layer.GetLayerDefn())
                _fill(out, layer, layer_kinds(layers[fam]), gid, versions.get(gid), geom, feature.get("properties") or {})
                if old is not None:
                    layer.SetFeature(out)
                else:
                    layer.CreateFeature(out)
                index[gid] = (fam, out.GetFID())
                written.append(gid)
            for gid in deletes:
                if edited_since_read(gid, gone_is_edit=False):
                    late.append(gid)
                    continue
                old = index.pop(gid, None)
                if old is not None:
                    ds.GetLayerByName(layers[old[0]]).DeleteFeature(old[1])
                removed.append(gid)
            # Read the written rows back before committing, so the baselines are
            # what this call wrote even if another edit is saved right after.
            types = {**meta.layer_types, **new_types}
            for gid in written if baselines else []:
                fam, fid = index[gid]
                layer = ds.GetLayerByName(layers[fam])
                row = _read_row(layer.GetFeature(fid), layer_kinds(layers[fam]), types.get(fam, ""))
                if row is not None:
                    touched[gid] = row
            ds.CommitTransaction()
        finally:
            ds = None

    with closing(sqlite3.connect(path)) as db, db:
        if baselines:
            db.executemany("DELETE FROM geohub_baseline WHERE geohub_id = ?", [(g,) for g in removed])
        rows = []
        for gid, row in touched.items():
            base = _baseline(row, int(versions.get(gid) or 0), readonly)
            rows.append((gid, base.version, base.hash, json.dumps(base.props, sort_keys=True)))
        db.executemany(
            "INSERT OR REPLACE INTO geohub_baseline (geohub_id, version, hash, props) VALUES (?, ?, ?, ?)", rows
        )
        if new_types:
            _put_meta(db, {"layer_types": json.dumps({**meta.layer_types, **new_types})})
    if held is not None:
        held.extend(late)
    for name in new_layers:
        _copy_form_config(path, next(n for n in layers.values() if n not in new_layers), name)
    return new_layers


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _id_index(path: str, layers: dict[str, str]) -> dict[str, tuple[str, int]]:
    """geohub_id -> (family, fid) over all clone layers, without reading geometries."""
    index: dict[str, tuple[str, int]] = {}
    with closing(sqlite3.connect(path)) as db:
        for fam, name in layers.items():
            for fid, gid in db.execute(f"SELECT fid, {GEOHUB_ID} FROM {_quote(name)} WHERE {GEOHUB_ID} IS NOT NULL"):
                index[str(gid)] = (fam, int(fid))
    return index


def _fill(out, layer, kinds: dict[str, str], gid: str, version: int | None, geom: dict | None, props: dict) -> None:
    out.SetField(GEOHUB_ID, gid)
    if version is None:
        out.SetFieldNull(GEOHUB_VERSION)
    else:
        out.SetFieldInteger64(out.GetFieldIndex(GEOHUB_VERSION), int(version))
    if geom:
        out.SetField(GEOHUB_GEOMTYPE, geom["type"])
    else:
        out.SetFieldNull(GEOHUB_GEOMTYPE)
    for name, kind in kinds.items():
        if name not in SYSTEM_COLUMNS:
            _set_value(out, name, kind, props.get(name))
    if layer.GetGeomType() != ogr.wkbNone:
        g = ogr.CreateGeometryFromJson(json.dumps(to_multi(geom))) if geom else None
        out.SetGeometry(ogr.ForceTo(g, layer.GetGeomType()) if g is not None else None)


def _add_family_layer(ds, title: str, fam: str, sibling: str | None) -> str:
    """Create the layer for a family first seen after cloning, with the sibling's columns."""
    name = layer_name(title, fam)
    specs: list[FieldSpec] = []
    if sibling is not None:
        for column, kind in _column_kinds(ds.GetLayerByName(sibling)).items():
            if column not in SYSTEM_COLUMNS:
                specs.append(FieldSpec(column, kind, column, False, None, None, False))  # type: ignore[arg-type]
    _create_layer(ds, name, fam, specs)
    return name


# ---------------------------------------------------------------- form config


def _gpkg_layer(path: str, name: str) -> QgsVectorLayer:
    return QgsVectorLayer(f"{path}|layername={name}", name, "ogr")


def _apply_form_config(path: str, name: str, specs: list[FieldSpec]) -> None:
    layer = _gpkg_layer(path, name)
    if not layer.isValid():
        raise RuntimeError(tx(f"layer {name} tidak dapat dibuka dari {path}", f"layer {name} cannot be opened from {path}"))
    fields = layer.fields()
    form = layer.editFormConfig()
    for spec in specs:
        idx = fields.indexOf(spec.name)
        if idx < 0:
            continue
        if spec.alias and spec.alias != spec.name:
            layer.setFieldAlias(idx, spec.alias)
        if spec.readonly:
            form.setReadOnly(idx, True)
            continue
        if spec.required:
            layer.setFieldConstraint(
                idx,
                QgsFieldConstraints.Constraint.ConstraintNotNull,
                QgsFieldConstraints.ConstraintStrength.ConstraintStrengthHard,
            )
        if spec.default is not None:
            layer.setDefaultValueDefinition(idx, QgsDefaultValue(QgsExpression.quotedValue(spec.default)))
        pairs = value_map(spec.domain)
        bounds = value_range(spec.domain)
        if pairs:
            entries = []
            for label, code in pairs:
                value = cell_value(spec.kind, code)
                entries.append({label: code if value is None else value})
            layer.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("ValueMap", {"map": entries}))
        elif bounds and spec.kind in ("integer", "decimal"):
            low, high = bounds
            limit = 2147483647 if spec.kind == "integer" else 1e15
            config = {
                "Min": low if low is not None else -limit,
                "Max": high if high is not None else limit,
                "Step": 1,
                "Style": "SpinBox",
                "AllowNull": not spec.required,
            }
            if spec.kind == "decimal":
                config["Precision"] = 6
            layer.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("Range", config))
    for column in SYSTEM_COLUMNS:
        idx = fields.indexOf(column)
        layer.setEditorWidgetSetup(idx, QgsEditorWidgetSetup("Hidden", {}))
        form.setReadOnly(idx, True)
    id_idx = fields.indexOf(GEOHUB_ID)
    layer.setDefaultValueDefinition(id_idx, QgsDefaultValue("uuid('WithoutBraces')", False))
    # Unique: copy/paste and split take the UUID default instead of a duplicate
    # id, which the SQLite unique index would reject on save.
    layer.setFieldConstraint(
        id_idx, QgsFieldConstraints.Constraint.ConstraintUnique, QgsFieldConstraints.ConstraintStrength.ConstraintStrengthHard
    )
    layer.setFieldSplitPolicy(id_idx, Qgis.FieldDomainSplitPolicy.DefaultValue)
    layer.setFieldDuplicatePolicy(id_idx, Qgis.FieldDuplicatePolicy.DefaultValue)
    layer.setEditFormConfig(form)
    table = layer.attributeTableConfig()
    table.update(fields)
    columns = table.columns()
    for column in columns:
        if column.name in SYSTEM_COLUMNS:
            column.hidden = True
    table.setColumns(columns)
    layer.setAttributeTableConfig(table)
    _save_style(layer)


_FORM_CATEGORIES = (
    QgsMapLayer.StyleCategory.Fields | QgsMapLayer.StyleCategory.Forms | QgsMapLayer.StyleCategory.AttributeTable
)


def _copy_form_config(path: str, source: str, target: str) -> None:
    src = _gpkg_layer(path, source)
    dst = _gpkg_layer(path, target)
    doc = QDomDocument()
    error = src.exportNamedStyle(doc, QgsReadWriteContext(), _FORM_CATEGORIES)
    if error:
        raise RuntimeError(error)
    dst.importNamedStyle(doc, _FORM_CATEGORIES)
    _save_style(dst)


def _save_style(layer: QgsVectorLayer) -> None:
    error = save_default_style(layer, STYLE_NAME)
    if error:
        raise RuntimeError(tx(f"gaya layer {layer.name()} tidak dapat disimpan: {error}", f"the style of layer {layer.name()} could not be saved: {error}"))


# ---------------------------------------------------------------- project


def read_only_group_names(title: str) -> tuple[str, str]:
    """A read-only clone's group name in either language: a saved project may have been made in the other one."""
    return f"{title} (hanya baca)", f"{title} (read-only)"


def read_only_group_name(title: str, can_write: bool) -> str:
    return title if can_write else tx(f"{title} (hanya baca)", f"{title} (read-only)")


def layer_clone_path(layer) -> str | None:
    """Absolute path of the GeoHub clone ``layer`` reads from, else None.

    Derived from the layer's own source (an OGR GeoPackage layer whose file
    holds the clone metadata), so a clone is recognised also in an unsaved
    project, when the .gpkg is opened by hand, or after the folder was moved.
    ``CLONE_PROPERTY`` is refreshed to the derived path when it differs.
    """
    if not isinstance(layer, QgsVectorLayer) or layer.providerType() != "ogr":
        return None
    path = layer.source().split("|")[0]
    if not path.lower().endswith(".gpkg"):
        return None
    path = os.path.abspath(path)
    try:
        open_clone(path)
    except ValueError:
        return None
    if layer.customProperty(CLONE_PROPERTY) != path:
        layer.setCustomProperty(CLONE_PROPERTY, path)
    return path


def add_clone_to_project(path: str, project: QgsProject | None = None) -> list[QgsVectorLayer]:
    """Add the clone's layers to ``project`` in a group named after the dataset."""
    project = project or QgsProject.instance()
    meta = open_clone(path)
    group = project.layerTreeRoot().insertGroup(0, read_only_group_name(meta.title, meta.can_write))
    added: list[QgsVectorLayer] = []
    for name in clone_layers(path).values():
        layer = _gpkg_layer(path, name)
        if not layer.isValid():
            continue
        layer.setCustomProperty(CLONE_PROPERTY, path)
        if not meta.can_write:
            layer.setReadOnly(True)
        project.addMapLayer(layer, False)
        group.addLayer(layer)
        added.append(layer)
    return added


class CloneTask(QgsTask):
    """Runs ``clone_dataset`` in the background; ``on_done(info, error)`` runs on the main thread."""

    def __init__(self, connection: Connection, asset: dict, folder: str, on_done):
        super().__init__(f"Clone {asset.get('title') or asset['id']}", QgsTask.Flag.CanCancel)
        self.connection = connection
        self.asset_id = asset["id"]
        self.folder = folder
        self.on_done = on_done
        self.feedback = QgsFeedback()
        self.feedback.progressChanged.connect(self.setProgress)
        self.info: CloneInfo | None = None
        self.error: Exception | None = None

    def run(self) -> bool:
        client = make_client(self.connection.base_url, self.connection.authcfg)
        try:
            self.info = clone_dataset(client, self.connection, self.asset_id, self.folder, self.feedback)
        except Exception as exc:  # noqa: BLE001 - reported to the user in finished()
            self.error = exc
            return False
        return True

    def cancel(self) -> None:
        self.feedback.cancel()
        super().cancel()

    def finished(self, result: bool) -> None:
        self.on_done(self.info, self.error)
