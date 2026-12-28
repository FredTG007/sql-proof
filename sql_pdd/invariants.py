"""The six semantic invariants checked on every (old result, new result) pair."""

from __future__ import annotations

import datetime as dt
import math
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from .engine import QueryResult

INVARIANTS = [
    (1, "row_count", "Row-count conservation",
     "The new query returns exactly as many rows as the old query (catches silent row drops and additions)."),
    (2, "zero_fanout", "Zero join fanout / grain preservation",
     "No grain key (or full row when no grain) appears more often in the new output than in the old one (catches many-to-many multiplication)."),
    (3, "grain_unique", "Primary-key uniqueness of output grain",
     "The declared/inferred output grain stays unique in the new output whenever it is unique in the old output."),
    (4, "non_null", "Non-null contract preservation",
     "Columns that contain no NULLs in the old output contain no NULLs in the new output."),
    (5, "sum_conservation", "Financial / metric sum conservation",
     "SUM of every numeric output column is identical (within float tolerance): no silent revenue drift."),
    (6, "equivalence", "Row-by-row semantic equivalence",
     "Outputs are equal as multisets of full rows (NULL-safe, float tolerance, column order by name; ordered when ORDER BY applies)."),
]
INV_IDS = [i[0] for i in INVARIANTS]
INV_NAMES = {i[0]: i[2] for i in INVARIANTS}
INV_KEYS = {i[0]: i[1] for i in INVARIANTS}


# ---------------------------------------------------------------- value normalisation
def is_numeric(v: Any) -> bool:
    return isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)


def is_exact(v: Any) -> bool:
    """INTEGER / BIGINT / DECIMAL values: compared exactly, never through float rounding or tolerance."""
    if isinstance(v, Decimal):
        return v.is_finite()
    return isinstance(v, int) and not isinstance(v, bool)


def norm(v: Any) -> Any:
    """Hashable, NULL-safe canonical form used for multiset comparison."""
    if v is None or isinstance(v, (bool, str, dt.date, dt.datetime, dt.time)):
        return v
    if is_exact(v):
        # int == Decimal == float compare (and hash) by exact value, so 10 / Decimal("10.00") / 10.0 still match,
        # but 1709424000 and 1709424001 (epoch seconds) are not collapsed by 12-digit float rounding.
        return v
    if is_numeric(v):
        f = float(v)
        if math.isnan(f):
            return ("NaN",)
        if f == 0:
            return 0.0
        if math.isinf(f):
            return f
        return float(f"{f:.12g}")
    return repr(v)


def sort_key(v: Any) -> tuple:
    if v is None:
        return (0, "")
    if is_numeric(v):
        f = float(v)
        return (1, f if not math.isnan(f) else math.inf)
    return (2, type(v).__name__, str(v))


def row_sort_key(row: tuple) -> tuple:
    return tuple(sort_key(v) for v in row)


def values_close(a: Any, b: Any, tol: float) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if is_exact(a) and is_exact(b):
        return a == b  # exact types: the float tolerance must not hide off-by-one on large ints / decimals
    if is_numeric(a) and is_numeric(b):
        fa, fb = float(a), float(b)
        if math.isnan(fa) or math.isnan(fb):
            return math.isnan(fa) and math.isnan(fb)
        return math.isclose(fa, fb, rel_tol=tol, abs_tol=tol)
    return norm(a) == norm(b)


def rows_close(a: tuple, b: tuple, tol: float) -> bool:
    return len(a) == len(b) and all(values_close(x, y, tol) for x, y in zip(a, b))


def multiset_diff(old: list[tuple], new: list[tuple], tol: float = 1e-9) -> tuple[list[tuple], list[tuple]]:
    """Return (rows missing from new, rows extra in new) under NULL-safe multiset semantics."""
    co = Counter(tuple(norm(v) for v in r) for r in old)
    cn = Counter(tuple(norm(v) for v in r) for r in new)
    if co == cn:
        return [], []
    remaining = list(new)
    missing = []
    for r in old:
        for j, cand in enumerate(remaining):
            if rows_close(r, cand, tol):
                remaining.pop(j)
                break
        else:
            missing.append(r)
    return missing, remaining


def multiset_equal(old: list[tuple], new: list[tuple], tol: float = 1e-9) -> bool:
    m, e = multiset_diff(old, new, tol)
    return not m and not e


# ---------------------------------------------------------------- alignment
@dataclass
class Aligned:
    columns: list[str]
    old_rows: list[tuple]
    new_rows: list[tuple]
    mismatch: dict | None = None


def align(old: QueryResult, new: QueryResult) -> Aligned:
    oc, nc = old.columns, new.columns
    lo, ln = [c.lower() for c in oc], [c.lower() for c in nc]
    if lo == ln:
        return Aligned(list(oc), old.rows, new.rows)
    if len(set(lo)) == len(lo) and len(set(ln)) == len(ln) and set(lo) == set(ln):
        perm = [ln.index(c) for c in lo]
        return Aligned(list(oc), old.rows, [tuple(r[i] for i in perm) for r in new.rows])
    common = [c for c in lo if c in ln and lo.count(c) == 1 and ln.count(c) == 1]
    mismatch = {
        "old_columns": list(oc), "new_columns": list(nc),
        "missing_in_new": [c for c, l in zip(oc, lo) if l not in ln],
        "extra_in_new": [c for c, l in zip(nc, ln) if l not in lo],
    }
    oi = [lo.index(c) for c in common]
    ni = [ln.index(c) for c in common]
    return Aligned([oc[i] for i in oi], [tuple(r[i] for i in oi) for r in old.rows],
                   [tuple(r[i] for i in ni) for r in new.rows], mismatch)


# ---------------------------------------------------------------- checks
@dataclass
class Check:
    inv: int
    passed: bool | None  # None = not applicable
    detail: str = ""
    data: dict = field(default_factory=dict)


@dataclass
class CheckContext:
    grain: list[str] | None = None
    order_keys: list[str] | None = None
    new_ordered: bool = False
    tolerance: float = 1e-9


def fmt(v: Any) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, str):
        return repr(v)
    if isinstance(v, float):
        return f"{v:.10g}"
    return str(v)


def _key_str(cols: list[str], key: tuple) -> str:
    return ", ".join(f"{c} = {fmt(v)}" for c, v in zip(cols, key))


def is_identifier(col: str) -> bool:
    """Identifier-like output columns are excluded from metric sums (summing ids is meaningless)."""
    low = col.lower()
    return low == "id" or low.endswith("_id") or low.endswith("_key")


def _grain_idx(cols: list[str], grain: list[str] | None) -> list[int] | None:
    if not grain:
        return None
    low = [c.lower() for c in cols]
    try:
        return [low.index(g.lower()) for g in grain]
    except ValueError:
        return None


def _sum(values: list[Any]) -> Any:
    vals = [v for v in values if is_numeric(v)]
    if not vals:
        return Decimal(0)
    if all(isinstance(v, (int, Decimal)) for v in vals):
        return sum((Decimal(v) for v in vals), Decimal(0))
    return math.fsum(float(v) for v in vals)


def evaluate(old: QueryResult, new: QueryResult, ctx: CheckContext) -> list[Check]:
    if not old.ok or not new.ok:
        who = "new" if not new.ok else "old"
        err = new.error if not new.ok else old.error
        checks = [Check(i, None, "") for i in INV_IDS[:-1]]
        checks.append(Check(6, False, f"only the {who} query raised an error: {err}", {"error_side": who, "error": err}))
        return checks

    a = align(old, new)
    cols, O, N, tol = a.columns, a.old_rows, a.new_rows, ctx.tolerance
    out: list[Check] = []

    # 1 row count
    out.append(Check(1, len(O) == len(N),
                     f"old returns {len(O)} row(s), new returns {len(N)} row(s)",
                     {"old_rows": len(O), "new_rows": len(N)}))

    # 2 fanout / grain preservation
    gidx = _grain_idx(cols, ctx.grain)
    if gidx is not None:
        kcols = [cols[i] for i in gidx]
        co = Counter(tuple(norm(r[i]) for i in gidx) for r in O)
        cn = Counter(tuple(norm(r[i]) for i in gidx) for r in N)
        raw = {tuple(norm(r[i]) for i in gidx): tuple(r[i] for i in gidx) for r in N}
    else:
        kcols = cols
        co = Counter(tuple(norm(v) for v in r) for r in O)
        cn = Counter(tuple(norm(v) for v in r) for r in N)
        raw = {tuple(norm(v) for v in r): r for r in N}
    fan = [(k, co.get(k, 0), c) for k, c in cn.items() if c > 1 and c > co.get(k, 0)]
    if fan:
        k, oc_, nc_ = sorted(fan, key=lambda t: -t[2])[0]
        out.append(Check(2, False, f"{_key_str(kcols, raw[k])} appears {oc_}× in old output but {nc_}× in new output",
                         {"key_columns": kcols, "key": list(raw[k]), "old_count": oc_, "new_count": nc_, "fanned_keys": len(fan)}))
    else:
        out.append(Check(2, True, "no grain key is multiplied"))

    # 3 grain uniqueness
    if gidx is None:
        out.append(Check(3, None, "no output grain declared or inferable" if not ctx.grain else
                         f"grain column(s) {ctx.grain} not in output"))
    else:
        old_dups = [k for k, c in co.items() if c > 1]
        new_dups = [(k, c) for k, c in cn.items() if c > 1]
        if old_dups:
            out.append(Check(3, None, "old output itself violates the grain on this database", {"old_violates": True}))
        elif new_dups:
            k, c = new_dups[0]
            out.append(Check(3, False, f"grain ({', '.join(kcols)}) not unique in new output: {_key_str(kcols, raw[k])} occurs {c}×",
                             {"key_columns": kcols, "key": list(raw[k]), "count": c, "duplicate_keys": len(new_dups)}))
        else:
            out.append(Check(3, True, "grain unique in new output"))

    # 4 non-null contract
    viol = []
    for i, c in enumerate(cols):
        if not any(r[i] is None for r in O) and any(r[i] is None for r in N):
            viol.append(c)
    if viol:
        out.append(Check(4, False, f"column(s) {', '.join(viol)} contain NULL in new output but never in old output",
                         {"columns": viol}))
    else:
        out.append(Check(4, True, "non-null columns stay non-null"))

    # 5 sum conservation
    gset = {cols[i] for i in gidx} if gidx else set()
    numeric = [i for i, c in enumerate(cols) if c not in gset and not is_identifier(c) and
               any(is_numeric(r[i]) for r in O + N)]
    drift = []
    for i in numeric:
        so, sn = _sum([r[i] for r in O]), _sum([r[i] for r in N])
        if not values_close(so, sn, max(tol, 1e-9)):
            drift.append({"column": cols[i], "old_sum": so, "new_sum": sn})
    if not numeric:
        out.append(Check(5, True, "no numeric output columns (vacuous)", {"vacuous": True}))
    elif drift:
        d = drift[0]
        out.append(Check(5, False, f"SUM({d['column']}) old = {fmt(d['old_sum'])}, new = {fmt(d['new_sum'])}",
                         {"drift": drift}))
    else:
        out.append(Check(5, True, f"sums of {len(numeric)} numeric column(s) conserved"))

    # 6 full equivalence
    if a.mismatch:
        out.append(Check(6, False, f"output columns differ: missing in new {a.mismatch['missing_in_new']}, "
                                   f"extra in new {a.mismatch['extra_in_new']}", {"mismatch": a.mismatch}))
        return out
    missing, extra = multiset_diff(O, N, tol)
    if missing or extra:
        out.append(Check(6, False, f"{len(missing)} old row(s) missing from new output, {len(extra)} extra row(s) in new output",
                         {"missing": missing, "extra": extra}))
    elif ctx.order_keys and ctx.new_ordered is not None:
        kidx = _grain_idx(cols, ctx.order_keys)
        if kidx is not None:
            so = [tuple(norm(r[i]) for i in kidx) for r in O]
            sn = [tuple(norm(r[i]) for i in kidx) for r in N]
            if so != sn:
                out.append(Check(6, False, f"same rows but different order on ORDER BY key(s) {ctx.order_keys}", {"order": True}))
                return out
        out.append(Check(6, True, "outputs identical (ordered)"))
    else:
        out.append(Check(6, True, "outputs identical as multisets"))
    return out
