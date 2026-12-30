from decimal import Decimal

from sql_pdd.engine import QueryResult
from sql_pdd.invariants import CheckContext, align, evaluate, multiset_diff, multiset_equal
from sql_pdd.schema import schema_from_dict
from sql_pdd.verifier import verify


def test_null_safe_multiset_equality():
    assert multiset_equal([(1, None), (None, None)], [(None, None), (1, None)])
    assert not multiset_equal([(1, None)], [(1, 0)])


def test_multiplicity_matters():
    assert not multiset_equal([(1,), (1,)], [(1,)])
    missing, extra = multiset_diff([(1,)], [(1,), (1,)])
    assert missing == [] and extra == [(1,)]


def test_order_insensitive_without_order_by():
    assert multiset_equal([(1, "a"), (2, "b")], [(2, "b"), (1, "a")])


def test_float_tolerance_and_numeric_types():
    assert multiset_equal([(0.1 + 0.2,)], [(0.3,)])
    assert multiset_equal([(Decimal("10.00"),)], [(10,)])
    assert multiset_equal([(-0.0,)], [(0.0,)])
    assert not multiset_equal([(0.3,)], [(0.31,)])


def test_strings_are_case_and_whitespace_sensitive():
    assert not multiset_equal([("a",)], [("A",)])
    assert not multiset_equal([("a",)], [("a ",)])


def test_column_order_aligned_by_name():
    o = QueryResult(["id", "amt"], [(1, 5)])
    n = QueryResult(["AMT", "id"], [(5, 1)])
    a = align(o, n)
    assert a.mismatch is None and a.new_rows == [(1, 5)]
    checks = evaluate(o, n, CheckContext(grain=["id"]))
    assert all(c.passed for c in checks)


def test_column_mismatch_reported():
    o = QueryResult(["id", "amt"], [(1, 5)])
    n = QueryResult(["id", "amount"], [(1, 5)])
    c6 = evaluate(o, n, CheckContext())[-1]
    assert c6.passed is False
    assert c6.data["mismatch"]["missing_in_new"] == ["amt"]
    assert c6.data["mismatch"]["extra_in_new"] == ["amount"]


def test_ordered_comparison_on_order_keys():
    o = QueryResult(["id", "v"], [(1, "a"), (2, "b")])
    n = QueryResult(["id", "v"], [(2, "b"), (1, "a")])
    ctx = CheckContext(order_keys=["id"], new_ordered=True)
    assert evaluate(o, n, ctx)[-1].passed is False
    assert evaluate(o, o, ctx)[-1].passed is True
    # ties on the order key are allowed to come back in any order
    o2 = QueryResult(["k", "v"], [(1, "a"), (1, "b")])
    n2 = QueryResult(["k", "v"], [(1, "b"), (1, "a")])
    assert evaluate(o2, n2, CheckContext(order_keys=["k"], new_ordered=True))[-1].passed is True


def test_one_sided_error_fails_equivalence():
    o = QueryResult(["x"], [(1,)])
    n = QueryResult([], [], error="ConversionException: boom")
    checks = evaluate(o, n, CheckContext())
    assert checks[-1].passed is False and "new" in checks[-1].detail
    assert all(c.passed is None for c in checks[:-1])


def test_exact_numerics_are_not_compared_with_float_tolerance():
    # BIGINT epoch seconds / epoch millis and wide DECIMALs: an off-by-one is a real difference, even though it is
    # below the 1e-9 relative float tolerance and beyond 12 significant digits.
    assert not multiset_equal([(1709424000,)], [(1709424001,)])
    assert not multiset_equal([(1709424000000,)], [(1709424000999,)])
    assert not multiset_equal([(Decimal("12345678901234.56"),)], [(Decimal("12345678901234.57"),)])
    assert multiset_equal([(Decimal("1709424000.00"),)], [(1709424000,)])
    # floats keep the tolerance
    assert multiset_equal([(1709424000.0,)], [(1709424000.0000002,)])


def test_verify_fails_bigint_epoch_ms_off_by_one_second():
    schema = schema_from_dict({"tables": {"events": {"columns": {"id": "INTEGER", "created_at": "TIMESTAMP"},
                                                  "primary_key": ["id"]}}})
    where = "FROM events WHERE created_at >= TIMESTAMP '2023-01-01'"
    old = f"SELECT id, epoch_ms(created_at) AS ms {where}"  # BIGINT
    new = f"SELECT id, epoch_ms(created_at + INTERVAL 1 SECOND) AS ms {where}"
    r = verify(old, new, schema, trials=20, do_shrink=False)
    assert r.verdict == "FAIL"
