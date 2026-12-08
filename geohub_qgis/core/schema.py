"""Map a GeoHub layer schema to the field list a QGIS layer should have."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

FieldKind = Literal["text", "integer", "decimal", "boolean", "date", "datetime"]

# Schema data types (including older names the server still accepts) -> kind.
_ALIASES = {
    "text": "text", "string": "text", "str": "text", "varchar": "text",
    "integer": "integer", "int": "integer", "bigint": "integer", "smallint": "integer", "long": "integer",
    "decimal": "decimal", "number": "decimal", "numeric": "decimal", "float": "decimal", "double": "decimal",
    "real": "decimal",
    "boolean": "boolean", "bool": "boolean",
    "date": "date", "datetime": "datetime", "timestamp": "datetime",
}  # fmt: skip


@dataclass(frozen=True)
class FieldSpec:
    name: str
    kind: FieldKind
    alias: str
    required: bool
    default: Any
    domain: dict | None
    readonly: bool


def date_kind(values: Iterable[Any]) -> Literal["date", "datetime"]:
    """`datetime` if any value carries a time part, otherwise `date`."""
    for value in values:
        if isinstance(value, str) and ("T" in value or " " in value.strip() or len(value) > 10):
            return "datetime"
    return "date"


def field_specs(
    schema: list[dict],
    readable: list[str] | None,
    props: Iterable[Mapping[str, Any]],
) -> list[FieldSpec]:
    """Build field specs from `config.schema`, restricted to `readable` (None = all).

    Properties present in `props` but absent from the schema become read-only text.
    """
    rows = list(props)
    allowed = None if readable is None else set(readable)
    specs: list[FieldSpec] = []
    registered: set[str] = set()
    for entry in schema:
        name = entry["name"]
        registered.add(name)
        if allowed is not None and name not in allowed:
            continue
        kind = _ALIASES.get(str(entry.get("dataType") or "").lower(), "text")
        if kind == "date":
            kind = date_kind(row.get(name) for row in rows)
        # The server stores `nullable` / `defaultValue`; `required` / `default` are accepted too.
        required = entry["required"] if "required" in entry else not entry.get("nullable", True)
        default = entry["default"] if "default" in entry else entry.get("defaultValue")
        specs.append(
            FieldSpec(
                name=name,
                kind=kind,
                alias=entry.get("alias") or name,
                required=bool(required),
                default=default,
                domain=entry.get("domain"),
                readonly=False,
            )
        )
    seen = {key for row in rows for key in row}
    for name in sorted(seen - registered):
        if allowed is not None and name not in allowed:
            continue
        specs.append(FieldSpec(name, "text", name, False, None, None, True))
    return specs
