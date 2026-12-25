"""Schema model: tables, typed columns, primary keys, foreign keys, output grain."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class SchemaError(ValueError):
    """Raised for malformed schema.json files."""


_KIND_PATTERNS = [
    ("bool", r"^(BOOL|BOOLEAN|LOGICAL)$"),
    ("int", r"^(TINYINT|SMALLINT|INT|INTEGER|BIGINT|HUGEINT|INT2|INT4|INT8|UTINYINT|USMALLINT|UINTEGER|UBIGINT|LONG|SHORT)$"),
    ("decimal", r"^(DECIMAL|NUMERIC)(\s*\(\s*\d+\s*(,\s*\d+\s*)?\))?$"),
    ("float", r"^(DOUBLE|FLOAT|REAL|FLOAT4|FLOAT8|DOUBLE PRECISION)$"),
    ("timestamp", r"^(TIMESTAMP|DATETIME|TIMESTAMPTZ|TIMESTAMP WITH TIME ZONE)$"),
    ("date", r"^DATE$"),
    ("string", r"^(VARCHAR|TEXT|STRING|CHAR|BPCHAR|NVARCHAR)(\s*\(\s*\d+\s*\))?$"),
]


def type_kind(sql_type: str) -> str:
    t = sql_type.strip().upper()
    for kind, pat in _KIND_PATTERNS:
        if re.match(pat, t):
            return kind
    raise SchemaError(f"unsupported column type {sql_type!r}")


@dataclass
class Column:
    name: str
    type: str
    nullable: bool = True
    values: list[Any] | None = None  # optional enum-like value hints

    @property
    def kind(self) -> str:
        return type_kind(self.type)

    @property
    def decimal_scale(self) -> int:
        m = re.search(r"\(\s*(\d+)\s*,\s*(\d+)\s*\)", self.type)
        if m:
            return int(m.group(2))
        if self.kind == "decimal":
            return 3  # DuckDB default DECIMAL(18,3)
        return 0

    @property
    def decimal_precision(self) -> int:
        m = re.search(r"\(\s*(\d+)\s*(,\s*\d+\s*)?\)", self.type)
        return int(m.group(1)) if m else 18

    @property
    def duck_type(self) -> str:
        if self.kind == "decimal" and "(" not in self.type:
            return "DECIMAL(18,3)"
        return self.type


@dataclass
class ForeignKey:
    columns: list[str]
    ref_table: str
    ref_columns: list[str]


@dataclass
class Table:
    name: str
    columns: list[Column]
    primary_key: list[str] = field(default_factory=list)
    foreign_keys: list[ForeignKey] = field(default_factory=list)

    def column(self, name: str) -> Column:
        for c in self.columns:
            if c.name == name:
                return c
        raise KeyError(name)

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def fk_for(self, col: str) -> ForeignKey | None:
        for fk in self.foreign_keys:
            if col in fk.columns:
                return fk
        return None

    def is_key(self, col: str) -> bool:
        """Key-like column: part of a PK/FK or named like an identifier."""
        if col in self.primary_key or self.fk_for(col):
            return True
        low = col.lower()
        return low == "id" or low.endswith("_id") or low.endswith("_key")


@dataclass
class Schema:
    tables: dict[str, Table]
    output_grain: list[str] | None = None
    enforce_primary_keys: bool = True
    enforce_foreign_keys: bool = False
    float_tolerance: float = 1e-9
    raw: dict = field(default_factory=dict)

    def table_order(self) -> list[str]:
        """Topological order (parents before children) by foreign keys."""
        order: list[str] = []
        visiting: set[str] = set()

        def visit(name: str) -> None:
            if name in order or name in visiting:
                return
            visiting.add(name)
            for fk in self.tables[name].foreign_keys:
                if fk.ref_table in self.tables and fk.ref_table != name:
                    visit(fk.ref_table)
            visiting.discard(name)
            order.append(name)

        for n in self.tables:
            visit(n)
        return order

    # -- validation of a concrete database ------------------------------
    def violations(self, db: dict[str, list[tuple]]) -> list[str]:
        out: list[str] = []
        for tname, table in self.tables.items():
            rows = db.get(tname, [])
            idx = {c: i for i, c in enumerate(table.column_names)}
            for c in table.columns:
                if not c.nullable:
                    if any(r[idx[c.name]] is None for r in rows):
                        out.append(f"{tname}.{c.name} is NOT NULL but contains NULL")
            if self.enforce_primary_keys and table.primary_key:
                seen = set()
                for r in rows:
                    k = tuple(r[idx[c]] for c in table.primary_key)
                    if any(v is None for v in k):
                        out.append(f"{tname} primary key contains NULL")
                    if k in seen:
                        out.append(f"{tname} primary key {k} duplicated")
                    seen.add(k)
            if self.enforce_foreign_keys:
                for fk in table.foreign_keys:
                    parent = self.tables.get(fk.ref_table)
                    if parent is None:
                        continue
                    pidx = {c: i for i, c in enumerate(parent.column_names)}
                    pkeys = {tuple(pr[pidx[c]] for c in fk.ref_columns) for pr in db.get(fk.ref_table, [])}
                    for r in rows:
                        k = tuple(r[idx[c]] for c in fk.columns)
                        if any(v is None for v in k):
                            continue
                        if k not in pkeys:
                            out.append(f"{tname}{fk.columns} -> {fk.ref_table} orphan {k}")
        return out


def _parse_columns(tname: str, spec: Any, pk: list[str]) -> list[Column]:
    cols: list[Column] = []
    if isinstance(spec, dict):
        items = []
        for name, cspec in spec.items():
            if isinstance(cspec, str):
                cspec = {"type": cspec}
            items.append({"name": name, **cspec})
    elif isinstance(spec, list):
        items = spec
    else:
        raise SchemaError(f"table {tname}: 'columns' must be an object or a list")
    for item in items:
        if not isinstance(item, dict) or "name" not in item or "type" not in item:
            raise SchemaError(f"table {tname}: every column needs 'name' and 'type'")
        name = item["name"]
        nullable = item.get("nullable")
        if nullable is None:
            nullable = name not in pk and not item.get("not_null", False)
        col = Column(name=name, type=str(item["type"]), nullable=bool(nullable), values=item.get("values"))
        col.kind  # validate type early
        cols.append(col)
    return cols


def _parse_fks(tname: str, spec: Any) -> list[ForeignKey]:
    fks: list[ForeignKey] = []
    if not spec:
        return fks
    if isinstance(spec, dict):  # shorthand {"customer_id": "customers.customer_id"}
        spec = [{"columns": [k], "references": v} for k, v in spec.items()]
    for item in spec:
        cols = item.get("columns") or item.get("column")
        if isinstance(cols, str):
            cols = [cols]
        ref = item.get("references")
        if isinstance(ref, str):
            if "." not in ref:
                raise SchemaError(f"table {tname}: foreign key reference {ref!r} must be 'table.column'")
            rt, rc = ref.split(".", 1)
            ref = {"table": rt, "columns": [rc]}
        if not cols or not isinstance(ref, dict) or "table" not in ref:
            raise SchemaError(f"table {tname}: malformed foreign key {item!r}")
        rcols = ref.get("columns") or ref.get("column") or cols
        if isinstance(rcols, str):
            rcols = [rcols]
        fks.append(ForeignKey(columns=list(cols), ref_table=ref["table"], ref_columns=list(rcols)))
    return fks


def schema_from_dict(data: dict) -> Schema:
    if not isinstance(data, dict) or "tables" not in data:
        raise SchemaError("schema must be a JSON object with a 'tables' key")
    tables: dict[str, Table] = {}
    for tname, tspec in data["tables"].items():
        if not isinstance(tspec, dict) or "columns" not in tspec:
            raise SchemaError(f"table {tname}: missing 'columns'")
        pk = tspec.get("primary_key") or []
        if isinstance(pk, str):
            pk = [pk]
        cols = _parse_columns(tname, tspec["columns"], pk)
        names = {c.name for c in cols}
        for p in pk:
            if p not in names:
                raise SchemaError(f"table {tname}: primary key column {p!r} not declared")
        fks = _parse_fks(tname, tspec.get("foreign_keys"))
        for fk in fks:
            for c in fk.columns:
                if c not in names:
                    raise SchemaError(f"table {tname}: foreign key column {c!r} not declared")
        tables[tname] = Table(name=tname, columns=cols, primary_key=list(pk), foreign_keys=fks)
    for t in tables.values():
        for fk in t.foreign_keys:
            if fk.ref_table not in tables:
                raise SchemaError(f"table {t.name}: foreign key references unknown table {fk.ref_table!r}")
    grain = data.get("output_grain")
    if isinstance(grain, str):
        grain = [grain]
    constraints = data.get("constraints", {})
    return Schema(
        tables=tables,
        output_grain=list(grain) if grain else None,
        enforce_primary_keys=bool(constraints.get("enforce_primary_keys", True)),
        enforce_foreign_keys=bool(constraints.get("enforce_foreign_keys", False)),
        float_tolerance=float(data.get("float_tolerance", 1e-9)),
        raw=data,
    )


def load_schema(path: str | Path) -> Schema:
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise SchemaError(f"schema file not found: {p}") from e
    except json.JSONDecodeError as e:
        raise SchemaError(f"schema file {p} is not valid JSON: {e}") from e
    return schema_from_dict(data)
