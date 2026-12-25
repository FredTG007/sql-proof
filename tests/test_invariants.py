"""Each invariant individually catches its bug class."""
import pytest

from sql_pdd.engine import QueryResult
from sql_pdd.invariants import CheckContext, evaluate
from sql_pdd.verifier import verify


def status(checks):
    return {c.inv: c.passed for c in checks}


# ---- unit level: crafted results --------------------------------------
def test_inv1_row_drop():
    s = status(evaluate(QueryResult(["id"], [(1,), (2,)]), QueryResult(["id"], [(1,)]), CheckContext(grain=["id"])))
    assert s[1] is False and s[2] is True and s[6] is False


def test_inv2_fanout_detected_against_old_multiplicity():
    o = QueryResult(["id", "amt"], [(1, 5), (2, 5)])
    n = QueryResult(["id", "amt"], [(1, 5), (1, 5), (2, 5)])
    c = evaluate(o, n, CheckContext(grain=["id"]))
    assert c[1].passed is False and c[1].data["old_count"] == 1 and c[1].data["new_count"] == 2


def test_inv2_no_grain_uses_full_rows_and_allows_existing_duplicates():
    o = QueryResult(["v"], [("a",), ("a",)])
    assert status(evaluate(o, QueryResult(["v"], [("a",), ("a",)]), CheckContext()))[2] is True
    assert status(evaluate(o, QueryResult(["v"], [("a",)] * 3), CheckContext()))[2] is False


def test_inv3_grain_uniqueness_and_not_applicable_when_old_violates():
    o = QueryResult(["id", "v"], [(1, "a"), (2, "b")])
    n = QueryResult(["id", "v"], [(1, "a"), (1, "b")])  # same row count, but grain broken
    s = status(evaluate(o, n, CheckContext(grain=["id"])))
    assert s[1] is True and s[3] is False
    o_bad = QueryResult(["id", "v"], [(1, "a"), (1, "b")])
    assert status(evaluate(o_bad, n, CheckContext(grain=["id"])))[3] is None
    assert status(evaluate(o, n, CheckContext(grain=None)))[3] is None


def test_inv4_non_null_contract():
    o = QueryResult(["id", "v"], [(1, 0), (2, 3)])
    n = QueryResult(["id", "v"], [(1, None), (2, 3)])
    c = evaluate(o, n, CheckContext(grain=["id"]))
    assert c[3].passed is False and c[3].data["columns"] == ["v"]
    # NULL already allowed in old output -> no contract
    o2 = QueryResult(["id", "v"], [(1, None), (2, 3)])
    assert status(evaluate(o2, QueryResult(["id", "v"], [(1, None), (2, None)]), CheckContext(grain=["id"])))[4] is True


def test_inv5_sum_drift_with_same_row_count():
    o = QueryResult(["id", "revenue"], [(1, 10), (2, 20)])
    n = QueryResult(["id", "revenue"], [(1, 10), (2, 21)])
    c = evaluate(o, n, CheckContext(grain=["id"]))
    assert c[0].passed and c[1].passed and c[4].passed is False
    assert c[4].data["drift"][0]["column"] == "revenue"


def test_inv5_ignores_identifier_columns_and_tolerates_float_noise():
    o = QueryResult(["customer_id", "x"], [(1, 0.1), (2, 0.2)])
    n = QueryResult(["customer_id", "x"], [(3, 0.30000000000000004), (4, 0.0)])
    assert status(evaluate(o, n, CheckContext()))[5] is True


def test_inv6_value_change_only_caught_by_equivalence():
    o = QueryResult(["id", "email"], [(1, "a@x.com")])
    n = QueryResult(["id", "email"], [(1, "A@X.COM")])
    s = status(evaluate(o, n, CheckContext(grain=["id"])))
    assert s == {1: True, 2: True, 3: True, 4: True, 5: True, 6: False}


# ---- end to end through DuckDB ----------------------------------------
@pytest.mark.parametrize("new_sql, broken", [
    ("select order_id, customer_id, amount from orders where amount > 0", 1),                       # row drop
    ("select o.order_id, o.customer_id, o.amount from orders o left join segments s on s.customer_id = o.customer_id", 2),
    ("select order_id, customer_id, amount from orders", None),                                       # identical
    ("select order_id, customer_id, nullif(amount, 0) as amount from orders", 4),                      # wait: see below
    ("select order_id, customer_id, amount * 2 as amount from orders", 5),
    ("select order_id, customer_id + 0 * order_id as customer_id, amount from orders union all select order_id, customer_id, amount from orders where false", None),
])
def test_end_to_end_invariant_detection(rich_schema, new_sql, broken):
    old = "select order_id, customer_id, coalesce(amount, 0) as amount from orders" if broken == 4 else \
        "select order_id, customer_id, amount from orders"
    if broken == 4:
        new_sql = "select order_id, customer_id, amount from orders"
    r = verify(old, new_sql, rich_schema, trials=40, seed=3)
    st = {s.id: s.status for s in r.invariants}
    if broken is None:
        assert r.verdict == "PASS", st
    else:
        assert r.verdict == "FAIL" and st[broken] == "FAIL", st
        assert r.counterexample is not None


def test_end_to_end_grain_violation_without_row_count_change(rich_schema):
    # replaces order_id with customer_id-derived key: same row count, grain duplicated
    old = "select order_id, amount from orders"
    new = "select coalesce(customer_id, 0) as order_id, amount from orders"
    r = verify(old, new, rich_schema, trials=40, seed=1)
    st = {s.id: s.status for s in r.invariants}
    assert st[3] == "FAIL" and st[1] == "PASS"
