"""sqlglot-based SQL analysis: parsing, literal mining, grain inference, clause diff."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

import sqlglot
from sqlglot import exp


class SQLParseError(ValueError):
    pass


def parse(sql: str, dialect: str = "duckdb") -> exp.Expression:
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except sqlglot.errors.ParseError as e:
        raise SQLParseError(str(e).splitlines()[0]) from e
    if tree is None:
        raise SQLParseError("empty SQL")
    if not isinstance(tree, exp.Query):
        raise SQLParseError(f"expected a SELECT query, got {type(tree).__name__}")
    return tree


def to_duckdb(sql: str, dialect: str = "duckdb") -> str:
    """Transpile *sql* from *dialect* to DuckDB (identity for duckdb)."""
    if dialect == "duckdb":
        parse(sql, dialect)  # validate
        return sql
    try:
        return sqlglot.transpile(sql, read=dialect, write="duckdb")[0]
    except sqlglot.errors.ParseError as e:
        raise SQLParseError(str(e).splitlines()[0]) from e


def _arg(node: exp.Expression, *names: str):
    for n in names:
        v = node.args.get(n)
        if v is not None:
            return v
    return None


def main_select(tree: exp.Expression) -> exp.Select | None:
    node = tree
    while isinstance(node, exp.Subquery):
        node = node.this
    if isinstance(node, exp.Select):
        return node
    return None


def cte_names(tree: exp.Expression) -> set[str]:
    return {c.alias_or_name for c in tree.find_all(exp.CTE)}


# ---------------------------------------------------------------- literals
@dataclass
class Literals:
    strings: list[str] = field(default_factory=list)
    numbers: list[Decimal] = field(default_factory=list)
    dates: list[dt.date] = field(default_factory=list)


def mine_literals(*trees: exp.Expression) -> Literals:
    lits = Literals()
    for tree in trees:
        for lit in tree.find_all(exp.Literal):
            parent = lit.parent
            if isinstance(parent, (exp.Limit, exp.Offset, exp.Group, exp.Order, exp.Ordered)):
                continue
            if lit.is_string:
                to = parent.args.get("to") if isinstance(parent, exp.Cast) else None
                tname = to.sql().upper() if to is not None else ""
                if tname.startswith("DATE") or tname.startswith("TIMESTAMP"):
                    try:
                        d = dt.date.fromisoformat(lit.this[:10])
                        if d not in lits.dates:
                            lits.dates.append(d)
                    except ValueError:
                        pass
                    continue
                if lit.this not in lits.strings:
                    lits.strings.append(lit.this)
            else:
                try:
                    n = Decimal(lit.this)
                except InvalidOperation:
                    continue
                if n not in lits.numbers:
                    lits.numbers.append(n)
    return lits


# ---------------------------------------------------------------- output analysis
def _output_names(sel: exp.Select) -> list[str]:
    return [s.alias_or_name for s in sel.selects]


def _match_output(sel: exp.Select, e: exp.Expression) -> str | None:
    names = _output_names(sel)
    if isinstance(e, exp.Literal) and not e.is_string:
        try:
            i = int(e.this) - 1
            return names[i] if 0 <= i < len(names) else None
        except ValueError:
            return None
    esql = e.sql()
    for s in sel.selects:
        inner = s.this if isinstance(s, exp.Alias) else s
        if inner.sql() == esql:
            return s.alias_or_name
    if isinstance(e, exp.Column) and e.name in names:
        return e.name
    return None


def order_keys(tree: exp.Expression) -> list[str] | None:
    """Output columns the top-level ORDER BY sorts on (None if unordered/opaque)."""
    sel = main_select(tree)
    order = tree.args.get("order") or (sel.args.get("order") if sel else None)
    if sel is None or order is None:
        return None
    keys = []
    for o in order.expressions:
        e = o.this if isinstance(o, exp.Ordered) else o
        m = _match_output(sel, e)
        if m is None:
            return None
        keys.append(m)
    return keys


def infer_grain(tree: exp.Expression, schema) -> tuple[list[str] | None, str]:
    sel = main_select(tree)
    if sel is None:
        return None, "none"
    group = sel.args.get("group")
    if group is not None and group.expressions:
        cols = [_match_output(sel, g) for g in group.expressions]
        if all(cols):
            return cols, "inferred from GROUP BY of old query"
    if sel.args.get("distinct") is not None:
        return _output_names(sel), "inferred from SELECT DISTINCT of old query"
    frm = _arg(sel, "from_", "from")
    base = frm.this if frm is not None else None
    if isinstance(base, exp.Table) and base.name in schema.tables and not sel.args.get("joins"):
        pk = schema.tables[base.name].primary_key
        out = []
        for p in pk:
            hit = None
            for s in sel.selects:
                inner = s.this if isinstance(s, exp.Alias) else s
                if isinstance(inner, exp.Column) and inner.name == p:
                    hit = s.alias_or_name
            if hit is None:
                break
            out.append(hit)
        else:
            if out:
                return out, f"inferred from primary key of base table {base.name}"
    if isinstance(base, exp.Table) and base.name in schema.tables:
        pk = schema.tables[base.name].primary_key
        alias = base.alias_or_name
        out = []
        for p in pk:
            hit = None
            for s in sel.selects:
                inner = s.this if isinstance(s, exp.Alias) else s
                if isinstance(inner, exp.Column) and inner.name == p and inner.table in ("", alias, base.name):
                    hit = s.alias_or_name
            if hit is None:
                break
            out.append(hit)
        else:
            if out:
                return out, f"inferred from primary key of driving table {base.name}"
    return None, "none"


# ---------------------------------------------------------------- explanation hints
@dataclass
class JoinInfo:
    side: str
    kind: str
    table: str
    alias: str
    on_columns: list[str]
    sql: str

    @property
    def label(self) -> str:
        parts = [p for p in (self.side, self.kind) if p]
        return (" ".join(parts) + " JOIN").strip() if parts else "JOIN"


def joins(tree: exp.Expression) -> list[JoinInfo]:
    out = []
    for j in tree.find_all(exp.Join):
        t = j.this
        tname = t.name if isinstance(t, exp.Table) else (t.alias_or_name or "subquery")
        alias = t.alias_or_name if t is not None else tname
        on = j.args.get("on")
        cols: list[str] = []
        if on is not None:
            for c in on.find_all(exp.Column):
                if c.table in (alias, tname) and c.name not in cols:
                    cols.append(c.name)
        for u in j.args.get("using") or []:
            nm = u.name if hasattr(u, "name") else str(u)
            if nm not in cols:
                cols.append(nm)
        out.append(JoinInfo(side=(j.side or "").upper(), kind=(j.kind or "").upper(), table=tname,
                            alias=alias, on_columns=cols, sql=j.sql(dialect="duckdb")))
    return out


@dataclass
class NotInInfo:
    column: str | None
    table: str | None
    sql: str


def not_in_subqueries(tree: exp.Expression) -> list[NotInInfo]:
    out = []
    for n in tree.find_all(exp.Not):
        inner = n.this
        if isinstance(inner, exp.Paren):
            inner = inner.this
        if isinstance(inner, exp.In) and inner.args.get("query") is not None:
            q = inner.args["query"]
            q = q.this if isinstance(q, exp.Subquery) else q
            col = tbl = None
            if isinstance(q, exp.Select) and q.selects:
                s = q.selects[0]
                col = s.alias_or_name
                frm = _arg(q, "from_", "from")
                if frm is not None and isinstance(frm.this, exp.Table):
                    tbl = frm.this.name
            text = f"{inner.this.sql(dialect='duckdb')} NOT IN ({q.sql(dialect='duckdb')})"
            out.append(NotInInfo(column=col, table=tbl, sql=text))
    return out


# ---------------------------------------------------------------- clause diff
def _conjuncts(e: exp.Expression | None) -> list[exp.Expression]:
    if e is None:
        return []
    if isinstance(e, (exp.Where, exp.Having)):
        e = e.this
    if isinstance(e, exp.And):
        return _conjuncts(e.left) + _conjuncts(e.right)
    if isinstance(e, exp.Paren) and isinstance(e.this, exp.And):
        return _conjuncts(e.this)
    return [e]


def _sql(e: exp.Expression) -> str:
    return e.sql(dialect="duckdb")


def _subquery_kind(node: exp.Expression) -> str | None:
    if isinstance(node, exp.Exists):
        return "NOT EXISTS" if isinstance(node.parent, exp.Not) else "EXISTS"
    if isinstance(node, exp.In) and node.args.get("query") is not None:
        p = node.parent
        while isinstance(p, exp.Paren):
            p = p.parent
        return "NOT IN (subquery)" if isinstance(p, exp.Not) else "IN (subquery)"
    return None


def features(tree: exp.Expression) -> dict[str, Any]:
    ctes = {c.alias_or_name: _sql(c.this) for c in tree.find_all(exp.CTE)}
    sel = main_select(tree)
    outputs: dict[str, str] = {}
    if sel is not None:
        for s in sel.selects:
            inner = s.this if isinstance(s, exp.Alias) else s
            outputs[s.alias_or_name] = _sql(inner)
    cnames = set(ctes)
    tables = sorted({t.name for t in tree.find_all(exp.Table) if t.name and t.name not in cnames})
    join_items: dict[str, str] = {}
    join_kinds: dict[str, str] = {}
    for j in joins(tree):
        key = j.table
        i = 2
        while key in join_items:
            key = f"{j.table}#{i}"
            i += 1
        join_items[key] = j.sql
        join_kinds[key] = j.label
    where: list[str] = []
    having: list[str] = []
    group: list[str] = []
    for s in tree.find_all(exp.Select):
        where += [_sql(c) for c in _conjuncts(s.args.get("where"))]
        having += [_sql(c) for c in _conjuncts(s.args.get("having"))]
        g = s.args.get("group")
        if g is not None:
            group += [_sql(x) for x in g.expressions]
    subq: list[str] = []
    for node in tree.walk():
        k = _subquery_kind(node)
        if k:
            subq.append(f"{k}: {_sql(node.parent if k.startswith('NOT') else node)}")
    aggs = sorted({_sql(a) for a in tree.find_all(exp.AggFunc) if not isinstance(a.parent, exp.Window)})
    windows = sorted({_sql(w) for w in tree.find_all(exp.Window)})
    modifiers: dict[str, str] = {}
    if sel is not None:
        order = tree.args.get("order") or sel.args.get("order")
        if order is not None:
            modifiers["ORDER BY"] = ", ".join(_sql(o) for o in order.expressions)
        lim = tree.args.get("limit") or sel.args.get("limit")
        if lim is not None:
            modifiers["LIMIT"] = _sql(lim)
        if sel.args.get("distinct") is not None:
            modifiers["DISTINCT"] = "DISTINCT"
    setops = sorted({type(s).__name__.upper() for s in tree.find_all(exp.Union, exp.Intersect, exp.Except)})
    return {
        "ctes": ctes, "outputs": outputs, "tables": tables, "joins": join_items, "join_kinds": join_kinds,
        "where": where, "having": having, "group_by": group, "subquery_predicates": subq,
        "aggregates": aggs, "windows": windows, "modifiers": modifiers, "set_operations": setops,
    }


def _keyed_diff(clause: str, old: dict, new: dict) -> list[dict]:
    out = []
    for k in old:
        if k not in new:
            out.append({"clause": clause, "change": "removed", "key": k, "old": old[k], "new": None})
        elif old[k] != new[k]:
            out.append({"clause": clause, "change": "changed", "key": k, "old": old[k], "new": new[k]})
    for k in new:
        if k not in old:
            out.append({"clause": clause, "change": "added", "key": k, "old": None, "new": new[k]})
    return out


def _list_diff(clause: str, old: list, new: list) -> list[dict]:
    out = []
    rem = list(new)
    for o in old:
        if o in rem:
            rem.remove(o)
        else:
            out.append({"clause": clause, "change": "removed", "key": None, "old": o, "new": None})
    for n in rem:
        out.append({"clause": clause, "change": "added", "key": None, "old": None, "new": n})
    return out


def clause_diff(old_tree: exp.Expression, new_tree: exp.Expression) -> list[dict]:
    fo, fn = features(old_tree), features(new_tree)
    diff: list[dict] = []
    diff += _keyed_diff("CTE", fo["ctes"], fn["ctes"])
    diff += _keyed_diff("SELECT column", fo["outputs"], fn["outputs"])
    diff += _list_diff("Table referenced", fo["tables"], fn["tables"])
    jd = _keyed_diff("JOIN", fo["joins"], fn["joins"])
    for d in jd:
        k = d["key"]
        ko, kn = fo["join_kinds"].get(k), fn["join_kinds"].get(k)
        if d["change"] == "changed" and ko != kn:
            d["note"] = f"join type changed: {ko} → {kn}"
        elif d["change"] == "added" and kn and "LEFT" in kn:
            d["note"] = "LEFT JOIN added: multiplies rows when the joined key is not unique"
        elif d["change"] == "added":
            d["note"] = f"{kn} added: drops rows without a match and multiplies rows on duplicate keys"
    diff += jd
    diff += _list_diff("WHERE predicate", fo["where"], fn["where"])
    diff += _list_diff("HAVING predicate", fo["having"], fn["having"])
    diff += _list_diff("GROUP BY", fo["group_by"], fn["group_by"])
    sd = _list_diff("Subquery predicate", fo["subquery_predicates"], fn["subquery_predicates"])
    for d in sd:
        if d["change"] == "added" and str(d["new"]).startswith("NOT IN"):
            d["note"] = "NOT IN (subquery) is UNKNOWN for every row once the subquery yields a NULL"
    diff += sd
    diff += _list_diff("Aggregate", fo["aggregates"], fn["aggregates"])
    diff += _list_diff("Window function", fo["windows"], fn["windows"])
    diff += _keyed_diff("Modifier", fo["modifiers"], fn["modifiers"])
    diff += _list_diff("Set operation", fo["set_operations"], fn["set_operations"])
    return diff
