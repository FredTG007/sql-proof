from sql_pdd.schema import schema_from_dict
from sql_pdd.shrink import shrink, total_rows
from sql_pdd.verifier import verify

SCHEMA = schema_from_dict({"tables": {
    "t": {"columns": {"id": {"type": "INTEGER", "nullable": False}, "cust_id": {"type": "INTEGER"},
                      "name": {"type": "VARCHAR"}, "amt": {"type": "DECIMAL(10,2)"}}, "primary_key": ["id"]},
    "u": {"columns": {"cust_id": {"type": "INTEGER"}, "note": {"type": "VARCHAR"}}},
}})


def test_shrinks_to_one_minimal_database_and_simplifies_values():
    from decimal import Decimal
    db = {
        "t": [(5, 3, "😀", Decimal("12.50")), (6, None, "x", None), (7, 3, "y", Decimal("-1")), (8, 2, "", Decimal("0"))],
        "u": [(3, "a"), (3, "b"), (9, "c"), (None, "d")],
    }

    def pred(tables):  # "some u.k value appears twice and t has a row with that k"
        from collections import Counter
        c = Counter(r[0] for r in tables["u"] if r[0] is not None)
        return any(c[r[1]] >= 2 for r in tables["t"])

    minimal, stats = shrink(SCHEMA, db, pred)
    assert pred(minimal)
    assert total_rows(minimal) == 3 and stats.original_rows == 8
    # 1-minimality: removing any single row breaks the predicate
    for t, rows in minimal.items():
        for i in range(len(rows)):
            cand = dict(minimal)
            cand[t] = rows[:i] + rows[i + 1:]
            assert not pred(cand)
    # values simplified: keys renamed to 1, irrelevant values canonical
    assert minimal["t"] == [(1, 1, "a", Decimal("0.00"))]
    assert len(minimal["u"]) == 2 and all(r[0] == 1 for r in minimal["u"])


def test_shrink_respects_constraints():
    db = {"t": [(1, 1, "a", None), (2, 1, "a", None)], "u": []}
    minimal, _ = shrink(SCHEMA, db, lambda tb: len(tb["t"]) >= 2)
    ids = [r[0] for r in minimal["t"]]
    assert len(ids) == len(set(ids)) and None not in ids


def test_scenario_counterexamples_are_small(examples):
    from sql_pdd.verifier import verify_files
    for name, max_rows in (("03_bug_left_join_fanout", 3), ("04_bug_not_in_null_trap", 2)):
        d = examples / name
        r = verify_files(d / "old.sql", d / "new.sql", d / "schema.json", trials=60, seed=9)
        ce = r.counterexample
        assert ce["minimal_rows"] <= max_rows, ce["tables"]
        assert ce["minimal_rows"] <= ce["original_rows"]


def test_no_shrink_flag_keeps_original(examples):
    from sql_pdd.verifier import verify_files
    d = examples / "04_bug_not_in_null_trap"
    r = verify_files(d / "old.sql", d / "new.sql", d / "schema.json", trials=20, seed=2, do_shrink=False)
    assert r.counterexample["minimal_rows"] == r.counterexample["original_rows"]
