"""Adversarial, seeded test-database generation.

Every generated database is small (0-6 rows per table) so counterexamples stay
readable. Two sources of databases are combined:

* a deterministic *adversarial suite*: one or more databases per edge-case
  category (empty tables, NULL keys, many-to-many explosions, orphans, ...);
* N *randomized trials*: seeded random mixtures of all value pools.

Declared primary keys and NOT NULL columns are respected (they are real
constraints); foreign keys are *not* enforced by default, because warehouses
rarely enforce them and orphans are exactly what breaks LEFT vs INNER joins.
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any

from .schema import Column, Schema, Table
from .sqlast import Literals

MAX_ROWS = 6
ORPHAN_INT = 99
ORPHAN_STR = "zz-orphan"

UNICODE_STRINGS = ["😀", "Zoë", "café", "cafe\u0301", "中文", "Ünïcødé", "", " ", "\t", "O'Brien", "NULL", "ﬁ", "Ω≈ç√"]
PLAIN_STRINGS = ["a", "b", "Alice", "alice", "ALICE", " alice", "alice ", "bob"]
INT_POOL = [0, 1, -1, 2, 7, 100, -100, 1_000_000]
DEC_POOL = ["0", "0.01", "-0.01", "1", "10", "-5.50", "99.99", "1234.56"]
FLOAT_POOL = [0.0, -0.0, 0.1, 0.2, 0.30000000000000004, -1.5, 1e10, 1e-10, 1.0]
NEGZERO_INT = [0, -1, -100, 0, -7]
NEGZERO_DEC = ["0", "-0.01", "-10", "0", "-99.99"]
BOUNDARY_DATES = [dt.date(2024, 2, 29), dt.date(2023, 12, 31), dt.date(2024, 1, 1), dt.date(2024, 1, 31),
                  dt.date(2024, 12, 31), dt.date(2023, 2, 28), dt.date(2024, 3, 1), dt.date(1970, 1, 1)]
TIMES = [dt.time(0, 0, 0), dt.time(23, 59, 59, 999999), dt.time(12, 0, 0)]

CATEGORIES = [
    "empty_database", "empty_table", "single_row", "null_keys", "duplicate_join_keys", "many_to_many",
    "orphan_foreign_keys", "null_metrics", "negative_zero_metrics", "boundary_dates", "same_day_ties",
    "unicode_strings", "case_whitespace", "literal_hits", "max_rows",
]


@dataclass
class Profile:
    category: str
    rows: tuple[int, int] = (1, 4)
    table_rows: dict[str, int] = field(default_factory=dict)
    key_domain: int = 3
    null_prob: float = 0.15
    key_null_prob: float = 0.1
    orphan_prob: float = 0.1
    dup_keys: bool = False
    string_pool: str = "mixed"   # mixed | unicode | case_ws | literal
    number_pool: str = "mixed"   # mixed | negzero
    date_pool: str = "mixed"     # mixed | boundary | ties
    force_key_nulls: bool = False
    force_orphans: bool = False
    force_metric_nulls: bool = False


@dataclass
class GeneratedDB:
    trial: int
    category: str
    tables: dict[str, list[tuple]]

    @property
    def total_rows(self) -> int:
        return sum(len(r) for r in self.tables.values())


def _variants(s: str) -> list[str]:
    return list(dict.fromkeys([s, s.upper(), s.capitalize(), f" {s}", f"{s} ", s.lower()]))


class _Ctx:
    def __init__(self, schema: Schema, literals: Literals, rng: random.Random, profile: Profile):
        self.schema, self.lits, self.rng, self.p = schema, literals, rng, profile
        self.values: dict[tuple[str, str], list[Any]] = {}
        self.tie_date = rng.choice(BOUNDARY_DATES + literals.dates)
        self.tie_time = rng.choice(TIMES)

    # -- pools ---------------------------------------------------------
    def string(self, col: Column) -> str:
        rng, p, lits = self.rng, self.p, self.lits.strings
        hints = [v for v in (col.values or []) if isinstance(v, str)]
        known = hints + [s for s in lits if s not in hints]
        if p.string_pool == "unicode":
            return rng.choice(UNICODE_STRINGS)
        if p.string_pool == "case_ws":
            base = known or ["alice"]
            return rng.choice([v for b in base for v in _variants(b)])
        if p.string_pool == "literal" and known:
            return rng.choice(known)
        if known and rng.random() < 0.55:
            pick = rng.choice(known)
            return pick if rng.random() < 0.8 else rng.choice(_variants(pick))
        return rng.choice(PLAIN_STRINGS + UNICODE_STRINGS)

    def _num_literals(self) -> list[Decimal]:
        out = []
        for n in self.lits.numbers:
            out += [n, n - 1, n + 1]
        return out

    def number(self, col: Column) -> Any:
        rng, kind = self.rng, col.kind
        neg = self.p.number_pool == "negzero"
        if kind == "int":
            pool = NEGZERO_INT if neg else INT_POOL + [int(n) for n in self._num_literals() if n == int(n)]
            return int(rng.choice(pool))
        if kind == "decimal":
            scale, prec = col.decimal_scale, col.decimal_precision
            pool = [Decimal(x) for x in (NEGZERO_DEC if neg else DEC_POOL)]
            if not neg:
                pool += self._num_literals()
            q = Decimal(1).scaleb(-scale)
            limit = Decimal(10) ** (prec - scale)
            pool = [x.quantize(q) for x in pool if abs(x) < limit]
            return rng.choice(pool or [Decimal(0).quantize(q)])
        pool = [0.0, -1.5, -0.0, -100.0] if neg else FLOAT_POOL + [float(n) for n in self._num_literals()]
        return float(rng.choice(pool))

    def date(self) -> dt.date:
        p, rng = self.p, self.rng
        if p.date_pool == "ties":
            return self.tie_date
        pool = list(BOUNDARY_DATES)
        for d in self.lits.dates:
            pool += [d, d - dt.timedelta(days=1), d + dt.timedelta(days=1)]
        if p.date_pool == "mixed" and rng.random() < 0.25:
            return self.tie_date  # encourage same-day ties
        return rng.choice(pool)

    def timestamp(self) -> dt.datetime:
        if self.p.date_pool == "ties":
            return dt.datetime.combine(self.tie_date, self.tie_time)
        return dt.datetime.combine(self.date(), self.rng.choice(TIMES))

    # -- per column ----------------------------------------------------
    def key_domain(self, col: Column) -> list[Any]:
        k = max(1, self.p.key_domain)
        if col.kind == "string":
            return [f"k{i}" for i in range(1, k + 1)]
        return list(range(1, k + 1))

    def value(self, table: Table, col: Column) -> Any:
        rng, p = self.rng, self.p
        nullable = col.nullable and col.name not in table.primary_key
        is_key = table.is_key(col.name) and col.kind in ("int", "string")
        if is_key:
            fk = table.fk_for(col.name)
            if nullable and (p.force_key_nulls and rng.random() < 0.5 or rng.random() < p.key_null_prob):
                return None
            orphan = ORPHAN_INT if col.kind == "int" else ORPHAN_STR
            if fk and not self.schema.enforce_foreign_keys and (
                    p.force_orphans and rng.random() < 0.5 or rng.random() < p.orphan_prob):
                return orphan
            pool = self.key_domain(col)
            if fk:
                rc = fk.ref_columns[fk.columns.index(col.name)]
                parent_vals = [v for v in self.values.get((fk.ref_table, rc), []) if v is not None]
                if parent_vals or self.schema.enforce_foreign_keys:
                    pool = parent_vals
                if not pool:
                    return None if nullable else orphan
            if p.dup_keys and col.name not in table.primary_key:
                return pool[0]
            return rng.choice(pool)
        if col.values:
            choices = list(col.values)
            if nullable and rng.random() < p.null_prob:
                return None
            if col.kind == "string" and p.string_pool in ("case_ws", "unicode"):
                return self.string(col)
            v = rng.choice(choices)
            return Decimal(str(v)) if col.kind == "decimal" else v
        metric = col.kind in ("int", "decimal", "float")
        if nullable:
            if metric and p.force_metric_nulls and rng.random() < 0.5:
                return None
            if rng.random() < p.null_prob:
                return None
        kind = col.kind
        if kind == "string":
            return self.string(col)
        if metric:
            return self.number(col)
        if kind == "date":
            return self.date()
        if kind == "timestamp":
            return self.timestamp()
        if kind == "bool":
            return rng.random() < 0.5
        raise AssertionError(kind)


def _fix_primary_key(ctx: _Ctx, table: Table, rows: list[list[Any]]) -> list[list[Any]]:
    if not table.primary_key or not ctx.schema.enforce_primary_keys:
        return rows
    idx = {c: i for i, c in enumerate(table.column_names)}
    pk = table.primary_key
    seen: set[tuple] = set()
    out = []
    for row in rows:
        key = tuple(row[idx[c]] for c in pk)
        if key in seen or any(v is None for v in key):
            fixed = False
            if len(pk) == 1 and table.column(pk[0]).kind in ("int", "string") and not table.fk_for(pk[0]):
                col = table.column(pk[0])
                n = 1
                while True:
                    cand = n if col.kind == "int" else f"k{n}"
                    if (cand,) not in seen:
                        row[idx[pk[0]]] = cand
                        fixed = True
                        break
                    n += 1
            else:
                for _ in range(25):
                    for c in pk:
                        # vary non-dup-forced columns first
                        if ctx.p.dup_keys and table.is_key(c) and len(pk) > 1 and any(not table.is_key(x) for x in pk):
                            continue
                        v = ctx.value(table, table.column(c))
                        row[idx[c]] = v
                    key = tuple(row[idx[c]] for c in pk)
                    if key not in seen and all(v is not None for v in key):
                        fixed = True
                        break
            if not fixed:
                continue
            key = tuple(row[idx[c]] for c in pk)
        seen.add(key)
        out.append(row)
    return out


def generate_db(schema: Schema, literals: Literals, rng: random.Random, profile: Profile) -> dict[str, list[tuple]]:
    ctx = _Ctx(schema, literals, rng, profile)
    db: dict[str, list[tuple]] = {}
    for tname in schema.table_order():
        table = schema.tables[tname]
        n = profile.table_rows.get(tname, rng.randint(*profile.rows))
        n = max(0, min(MAX_ROWS, n))
        rows = [[ctx.value(table, c) for c in table.columns] for _ in range(n)]
        rows = _fix_primary_key(ctx, table, rows)
        _force_features(ctx, table, rows)
        db[tname] = [tuple(r) for r in rows]
        for i, c in enumerate(table.column_names):
            ctx.values[(tname, c)] = [r[i] for r in rows]
    return db


def _force_features(ctx: _Ctx, table: Table, rows: list[list[Any]]) -> None:
    """Guarantee the profile's headline feature actually appears (when the schema allows it)."""
    if not rows:
        return
    p = ctx.p
    idx = {c: i for i, c in enumerate(table.column_names)}
    pk = set(table.primary_key)
    key_cols = [c for c in table.columns if table.is_key(c.name) and c.kind in ("int", "string") and c.name not in pk]
    if p.force_key_nulls:
        cands = [c for c in key_cols if c.nullable]
        if cands and not any(r[idx[c.name]] is None for c in cands for r in rows):
            rows[0][idx[cands[0].name]] = None
    if p.force_orphans and not ctx.schema.enforce_foreign_keys:
        cands = [c for c in table.columns if table.fk_for(c.name) and c.name not in pk]
        if cands:
            c = cands[0]
            orphan = ORPHAN_INT if c.kind == "int" else ORPHAN_STR
            if not any(r[idx[c.name]] == orphan for r in rows):
                rows[-1][idx[c.name]] = orphan
    if p.force_metric_nulls:
        cands = [c for c in table.columns if c.kind in ("int", "decimal", "float") and c.nullable
                 and not table.is_key(c.name)]
        if cands and not any(r[idx[c.name]] is None for c in cands for r in rows):
            rows[0][idx[cands[0].name]] = None


def _profiles_for(schema: Schema) -> list[Profile]:
    tables = list(schema.tables)
    full = {t: MAX_ROWS for t in tables}
    profs = [Profile("empty_database", table_rows={t: 0 for t in tables})]
    for t in tables:
        profs.append(Profile("empty_table", table_rows={t: 0}, rows=(1, 4)))
    profs += [
        Profile("single_row", table_rows={t: 1 for t in tables}, key_domain=1, null_prob=0.0, key_null_prob=0, orphan_prob=0),
        Profile("null_keys", rows=(2, 4), force_key_nulls=True, key_domain=2),
        Profile("duplicate_join_keys", rows=(2, 4), dup_keys=True, key_null_prob=0, orphan_prob=0, null_prob=0.05),
        Profile("many_to_many", table_rows={t: 3 for t in tables}, dup_keys=True, key_domain=1, key_null_prob=0, orphan_prob=0, null_prob=0),
        Profile("orphan_foreign_keys", rows=(2, 4), force_orphans=True, key_null_prob=0),
        Profile("null_metrics", rows=(2, 4), force_metric_nulls=True, key_null_prob=0, orphan_prob=0),
        Profile("negative_zero_metrics", rows=(2, 4), number_pool="negzero", key_null_prob=0, orphan_prob=0, null_prob=0),
        Profile("boundary_dates", rows=(2, 5), date_pool="boundary", key_null_prob=0, orphan_prob=0),
        Profile("same_day_ties", rows=(2, 5), date_pool="ties", key_null_prob=0, orphan_prob=0),
        Profile("unicode_strings", rows=(2, 4), string_pool="unicode", key_null_prob=0, orphan_prob=0),
        Profile("case_whitespace", rows=(2, 4), string_pool="case_ws", key_null_prob=0, orphan_prob=0),
        Profile("literal_hits", rows=(2, 4), string_pool="literal", key_null_prob=0, orphan_prob=0, null_prob=0),
        Profile("max_rows", table_rows=full, key_domain=3),
    ]
    return profs


def deterministic_suite(schema: Schema, literals: Literals, seed: int = 0, variants: int = 2) -> list[GeneratedDB]:
    out: list[GeneratedDB] = []
    for prof in _profiles_for(schema):
        n = 1 if prof.category == "empty_database" else variants
        for v in range(n):
            rng = random.Random(f"{seed}:{prof.category}:{sorted(prof.table_rows.items())}:{v}")
            db = generate_db(schema, literals, rng, prof)
            out.append(GeneratedDB(trial=len(out), category=prof.category, tables=db))
    return out


def random_profile(rng: random.Random) -> Profile:
    return Profile(
        "random",
        rows=(0, MAX_ROWS) if rng.random() < 0.3 else (1, 4),
        key_domain=rng.choice([1, 2, 2, 3, 3, 4]),
        null_prob=rng.choice([0.0, 0.1, 0.2, 0.4]),
        key_null_prob=rng.choice([0.0, 0.0, 0.1, 0.3]),
        orphan_prob=rng.choice([0.0, 0.1, 0.3]),
        dup_keys=rng.random() < 0.2,
        string_pool=rng.choice(["mixed", "mixed", "mixed", "unicode", "case_ws", "literal"]),
        number_pool=rng.choice(["mixed", "mixed", "negzero"]),
        date_pool=rng.choice(["mixed", "mixed", "boundary", "ties"]),
    )


def random_trials(schema: Schema, literals: Literals, n: int, seed: int, start: int = 0) -> list[GeneratedDB]:
    rng = random.Random(seed)
    out = []
    for i in range(n):
        sub = random.Random(rng.getrandbits(64))
        prof = random_profile(sub)
        out.append(GeneratedDB(trial=start + i, category="random", tables=generate_db(schema, literals, sub, prof)))
    return out


def profile_replace(p: Profile, **kw) -> Profile:  # small helper for tests
    return replace(p, **kw)
