"""Counterexample shrinking: delta-debugging row removal + value simplification."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable

from .schema import Column, Schema, Table

Tables = dict[str, list[tuple]]


@dataclass
class ShrinkStats:
    predicate_calls: int = 0
    accepted_steps: int = 0
    original_rows: int = 0
    minimal_rows: int = 0
    budget_exhausted: bool = False


def simple_values(table: Table, col: Column) -> list[Any]:
    """Candidate replacement values, simplest first (NULL after canonical values)."""
    kind = col.kind
    if table.is_key(col.name) and kind in ("int", "string"):
        cands: list[Any] = [1, 2, 3] if kind == "int" else ["k1", "k2", "k3"]
    elif col.values:
        cands = list(col.values)
        if kind == "decimal":
            cands = [Decimal(str(v)) for v in cands]
    elif kind == "int":
        cands = [0, 1, 10]
    elif kind == "decimal":
        q = Decimal(1).scaleb(-col.decimal_scale)
        cands = [Decimal(x).quantize(q) for x in ("0", "1", "10")]
    elif kind == "float":
        cands = [0.0, 1.0, 10.0]
    elif kind == "string":
        cands = ["a", "b"]
    elif kind == "date":
        cands = [dt.date(2024, 1, 1), dt.date(2024, 1, 2)]
    elif kind == "timestamp":
        cands = [dt.datetime(2024, 1, 1), dt.datetime(2024, 1, 2)]
    elif kind == "bool":
        cands = [False, True]
    else:
        cands = []
    if col.nullable and col.name not in table.primary_key:
        cands.append(None)
    return cands


def _rank(cands: list[Any], v: Any) -> int:
    for i, c in enumerate(cands):
        if c == v and type(c) is type(v) or (c is None and v is None):
            return i
    return len(cands) + 1


def total_rows(t: Tables) -> int:
    return sum(len(r) for r in t.values())


def shrink(schema: Schema, tables: Tables, predicate: Callable[[Tables], bool], max_calls: int = 2500) -> tuple[Tables, ShrinkStats]:
    stats = ShrinkStats(original_rows=total_rows(tables))
    cur: Tables = {k: list(v) for k, v in tables.items()}

    def test(cand: Tables) -> bool:
        if stats.predicate_calls >= max_calls:
            stats.budget_exhausted = True
            return False
        if schema.violations(cand):
            return False
        stats.predicate_calls += 1
        ok = predicate(cand)
        if ok:
            stats.accepted_steps += 1
        return ok

    changed = True
    while changed and not stats.budget_exhausted:
        changed = False
        # 1. drop whole tables
        for t in list(cur):
            if cur[t]:
                cand = dict(cur)
                cand[t] = []
                if test(cand):
                    cur, changed = cand, True
        # 2. ddmin-style chunk removal, halving chunk size down to single rows
        for t in list(cur):
            size = max(1, len(cur[t]) // 2)
            while size >= 1:
                i = 0
                while i < len(cur[t]):
                    cand = dict(cur)
                    cand[t] = cur[t][:i] + cur[t][i + size:]
                    if test(cand):
                        cur, changed = cand, True
                    else:
                        i += size
                size //= 2
        # 3. consistent renaming of integer key values to the smallest unused ones
        renamed, cur = _rename_keys(schema, cur, test)
        changed = changed or renamed
        # 4. per-value simplification
        for t in list(cur):
            table = schema.tables[t]
            for ri in range(len(cur[t])):
                for ci, col in enumerate(table.columns):
                    cands = simple_values(table, col)
                    v = cur[t][ri][ci]
                    r = _rank(cands, v)
                    for cv in cands[:r]:
                        row = list(cur[t][ri])
                        row[ci] = cv
                        cand = dict(cur)
                        cand[t] = cur[t][:ri] + [tuple(row)] + cur[t][ri + 1:]
                        if test(cand):
                            cur, changed = cand, True
                            break
    stats.minimal_rows = total_rows(cur)
    return cur, stats


def _rename_keys(schema: Schema, cur: Tables, test: Callable[[Tables], bool]) -> tuple[bool, Tables]:
    """Try mapping each integer key value v -> smallest unused positive int everywhere at once."""
    key_cols: list[tuple[str, int]] = []
    for t, table in schema.tables.items():
        for i, c in enumerate(table.columns):
            if table.is_key(c.name) and c.kind == "int":
                key_cols.append((t, i))
    values = sorted({r[i] for t, i in key_cols for r in cur.get(t, []) if isinstance(r[i], int)})
    any_change = False
    state = cur
    for v in values:
        used = {r[i] for t, i in key_cols for r in state.get(t, []) if isinstance(r[i], int)}
        target = next(n for n in range(1, v + 2) if n not in used or n == v)
        if target >= v:
            continue
        cand = {t: list(rows) for t, rows in state.items()}
        for t, i in key_cols:
            cand[t] = [tuple(target if (j == i and x == v) else x for j, x in enumerate(r)) for r in cand[t]]
        if test(cand):
            state, any_change = cand, True
    return any_change, state
