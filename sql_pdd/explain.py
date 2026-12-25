"""Plain-English explanations of why a minimal counterexample breaks the refactor."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from typing import Any

from .invariants import INV_NAMES, Check, fmt, is_numeric
from .schema import Schema
from .sqlast import JoinInfo, NotInInfo


def _pct(old: Any, new: Any) -> str:
    try:
        o, n = Decimal(str(old)), Decimal(str(new))
    except Exception:
        return ""
    if o == 0:
        return ""
    pct = (n - o) / abs(o) * 100
    return f" ({'+' if pct >= 0 else ''}{pct:.0f}%)"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _dup_joins(tables: dict, schema: Schema, joins: list[JoinInfo]) -> list[str]:
    out = []
    for j in joins:
        if j.table not in schema.tables or not j.on_columns:
            continue
        t = schema.tables[j.table]
        try:
            idx = [t.column_names.index(c) for c in j.on_columns]
        except ValueError:
            continue
        cnt = Counter(tuple(r[i] for i in idx) for r in tables.get(j.table, []))
        for key, c in cnt.items():
            if c > 1 and all(v is not None for v in key):
                kd = " and ".join(f"{col} = {fmt(v)}" for col, v in zip(j.on_columns, key))
                out.append((j, kd, c))
    return out


def explain(schema: Schema, tables: dict, checks: list[Check], old_cols: list[str], old_rows: list[tuple],
            new_rows: list[tuple], old_joins: list[JoinInfo], new_joins: list[JoinInfo],
            new_not_in: list[NotInInfo], old_not_in: list[NotInInfo]) -> list[str]:
    failed = {c.inv: c for c in checks if c.passed is False}
    if not failed:
        return []
    n_rows = sum(len(r) for r in tables.values())
    used = [t for t, r in tables.items() if r]
    lines = [f"On this {n_rows}-row database ({', '.join(f'{t}: {len(tables[t])}' for t in used) or 'all tables empty'}) "
             f"the old query returns {plural(len(old_rows), 'row')} and the new query returns {plural(len(new_rows), 'row')}."]

    # --- fanout root cause: duplicate keys in a joined table only the new query joins
    old_join_keys = {(j.table, j.label) for j in old_joins}
    fan = failed.get(2) or failed.get(3)
    if fan or (1 in failed and len(new_rows) > len(old_rows)):
        cands = [j for j in new_joins if (j.table, j.label) not in old_join_keys] or new_joins
        for j, kd, c in _dup_joins(tables, schema, cands):
            what = ""
            if fan and fan.data.get("key"):
                kc = fan.data["key_columns"]
                what = " " + ", ".join(f"{a} = {fmt(v)}" for a, v in zip(kc, fan.data["key"]))
                n = fan.data.get("new_count", fan.data.get("count"))
                lines.append(f"{kd} has {c} rows in `{j.table}`, so the {j.label} on `{j.table}` emits{what} "
                             f"{n} times instead of once — the join fans out because `{j.table}.{', '.join(j.on_columns)}` is not unique.")
            else:
                lines.append(f"{kd} has {c} rows in `{j.table}`, so the {j.label} on `{j.table}` multiplies matching rows.")
            break

    # --- NOT IN NULL trap
    for ni in new_not_in:
        if ni.table in tables and ni.table in schema.tables and ni.column:
            t = schema.tables[ni.table]
            if ni.column in t.column_names:
                i = t.column_names.index(ni.column)
                if any(r[i] is None for r in tables[ni.table]) and not old_not_in:
                    lines.append(f"`{ni.table}.{ni.column}` contains a NULL, so `{ni.sql}` evaluates to UNKNOWN (never TRUE) "
                                 f"for every row: the new query silently drops {'the 1 row' if len(old_rows) == 1 else f'all {len(old_rows)} rows'} that the old query returned.")

    # --- orphans + inner joins
    old_inner = {j.table for j in old_joins if j.label in ("JOIN", "INNER JOIN")}
    for j in new_joins:
        if j.label in ("JOIN", "INNER JOIN") and j.table not in old_inner and 1 in failed and len(new_rows) < len(old_rows):
            lines.append(f"The new query's {j.label} on `{j.table}` drops rows that have no matching `{j.table}` row "
                         f"(orphan or NULL keys), which the old query kept.")
            break

    # --- per-invariant facts
    if 1 in failed:
        d = failed[1].data
        lines.append(f"Row count: {d['old_rows']} → {d['new_rows']}.")
    if 2 in failed:
        lines.append(f"Fanout: {failed[2].detail}.")
    if 3 in failed:
        lines.append(f"Grain: {failed[3].detail}.")
    if 4 in failed:
        lines.append(f"Non-null contract: {failed[4].detail}.")
    if 5 in failed:
        for d in failed[5].data.get("drift", [])[:3]:
            lines.append(f"Metric drift: SUM({d['column']}) is {fmt(d['old_sum'])} in the old output but "
                         f"{fmt(d['new_sum'])} in the new output{' (no rows)' if not new_rows else ''}{_pct(d['old_sum'], d['new_sum'])}.")
    if 6 in failed:
        lines.append(f"Equivalence: {failed[6].detail}.")
    return lines


def failing_names(checks: list[Check]) -> list[str]:
    return [f"#{c.inv} {INV_NAMES[c.inv]}" for c in checks if c.passed is False]


__all__ = ["explain", "failing_names", "is_numeric"]
