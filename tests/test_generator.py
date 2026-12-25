import datetime as dt
import random
from decimal import Decimal

from sql_pdd.generator import (BOUNDARY_DATES, MAX_ROWS, ORPHAN_INT, UNICODE_STRINGS, deterministic_suite,
                               random_trials)
from sql_pdd.sqlast import Literals


def _by_cat(suite):
    out = {}
    for g in suite:
        out.setdefault(g.category, []).append(g)
    return out


def _col(schema, db, table, col):
    i = schema.tables[table].column_names.index(col)
    return [r[i] for r in db[table]]


def suite(schema, lits=None):
    return _by_cat(deterministic_suite(schema, lits or Literals(strings=["completed"]), seed=7))


def test_all_categories_present(rich_schema):
    cats = suite(rich_schema)
    for c in ["empty_database", "empty_table", "single_row", "null_keys", "duplicate_join_keys", "many_to_many",
              "orphan_foreign_keys", "null_metrics", "negative_zero_metrics", "boundary_dates", "same_day_ties",
              "unicode_strings", "case_whitespace", "literal_hits", "max_rows"]:
        assert c in cats, c


def test_row_bounds_and_primary_keys_respected(rich_schema):
    gens = deterministic_suite(rich_schema, Literals(), seed=1) + random_trials(rich_schema, Literals(), 80, seed=3)
    for g in gens:
        assert not rich_schema.violations(g.tables), (g.category, rich_schema.violations(g.tables))
        for rows in g.tables.values():
            assert 0 <= len(rows) <= MAX_ROWS


def test_empty_database_and_empty_table(rich_schema):
    cats = suite(rich_schema)
    assert all(len(r) == 0 for r in cats["empty_database"][0].tables.values())
    emptied = {t for g in cats["empty_table"] for t, rows in g.tables.items() if not rows}
    assert emptied == set(rich_schema.tables)


def test_single_row(rich_schema):
    for g in suite(rich_schema)["single_row"]:
        assert all(len(r) == 1 for r in g.tables.values())


def test_null_keys(rich_schema):
    gs = suite(rich_schema)["null_keys"]
    assert any(None in _col(rich_schema, g.tables, "orders", "customer_id") for g in gs)
    assert any(None in _col(rich_schema, g.tables, "segments", "customer_id") for g in gs)


def test_duplicate_join_keys_and_many_to_many(rich_schema):
    for cat in ("duplicate_join_keys", "many_to_many"):
        for g in suite(rich_schema)[cat]:
            seg = [v for v in _col(rich_schema, g.tables, "segments", "customer_id") if v is not None]
            assert len(seg) >= 2 and len(set(seg)) < len(seg), cat
    # many-to-many: both orders and segments repeat the same customer key
    g = suite(rich_schema)["many_to_many"][0]
    o = _col(rich_schema, g.tables, "orders", "customer_id")
    s = _col(rich_schema, g.tables, "segments", "customer_id")
    assert len(o) == 3 and len(set(o)) == 1 and len(s) == 3 and len(set(s)) == 1 and o[0] == s[0]


def test_orphan_foreign_keys(rich_schema):
    for g in suite(rich_schema)["orphan_foreign_keys"]:
        parents = set(_col(rich_schema, g.tables, "customers", "customer_id"))
        child = _col(rich_schema, g.tables, "orders", "customer_id")
        assert any(v is not None and v not in parents for v in child)
        assert ORPHAN_INT in child


def test_null_and_negative_zero_metrics(rich_schema):
    cats = suite(rich_schema)
    assert any(None in _col(rich_schema, g.tables, "orders", "amount") + _col(rich_schema, g.tables, "customers", "lifetime_value")
               for g in cats["null_metrics"])
    vals = [v for g in cats["negative_zero_metrics"] for v in _col(rich_schema, g.tables, "orders", "amount")]
    assert any(v == 0 for v in vals) and any(v is not None and v < 0 for v in vals)
    assert all(isinstance(v, Decimal) and v == v.quantize(Decimal("0.01")) for v in vals if v is not None)


def test_boundary_dates_and_same_day_ties(rich_schema):
    cats = suite(rich_schema)
    dates = [v for g in cats["boundary_dates"] for v in _col(rich_schema, g.tables, "customers", "signup_date") if v]
    assert dates and all(d in BOUNDARY_DATES for d in dates)
    all_dates = [d for g in deterministic_suite(rich_schema, Literals(), seed=0) + random_trials(rich_schema, Literals(), 60, 1)
                 for d in _col(rich_schema, g.tables, "customers", "signup_date") if d]
    assert dt.date(2024, 2, 29) in all_dates and dt.date(2023, 12, 31) in all_dates
    for g in cats["same_day_ties"]:
        ts = [v for v in _col(rich_schema, g.tables, "orders", "ordered_at") if v is not None]
        assert len(set(ts)) <= 1


def test_unicode_and_case_whitespace_strings(rich_schema):
    cats = suite(rich_schema)
    uni = [v for g in cats["unicode_strings"] for v in _col(rich_schema, g.tables, "customers", "email") if v is not None]
    assert uni and all(v in UNICODE_STRINGS for v in uni)
    pool = set()
    for seed in range(6):
        for g in _by_cat(deterministic_suite(rich_schema, Literals(strings=["completed"]), seed=seed))["case_whitespace"]:
            pool.update(v for v in _col(rich_schema, g.tables, "orders", "status") if v)
    assert pool <= {"completed", "COMPLETED", "Completed", " completed", "completed "}
    assert len(pool) >= 3


def test_literal_hits_use_mined_literals(rich_schema):
    for g in suite(rich_schema)["literal_hits"]:
        assert set(v for v in _col(rich_schema, g.tables, "orders", "status") if v) <= {"completed"}


def test_seeded_reproducibility(rich_schema):
    a = random_trials(rich_schema, Literals(), 20, seed=42)
    b = random_trials(rich_schema, Literals(), 20, seed=42)
    c = random_trials(rich_schema, Literals(), 20, seed=43)
    assert [g.tables for g in a] == [g.tables for g in b]
    assert [g.tables for g in a] != [g.tables for g in c]
    assert [g.tables for g in deterministic_suite(rich_schema, Literals(), 5)] == \
        [g.tables for g in deterministic_suite(rich_schema, Literals(), 5)]
