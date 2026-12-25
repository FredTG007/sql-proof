import pytest

from sql_pdd.verifier import verify_files

EXPECTED = {
    "01_valid_correlated_subquery_to_cte": "PASS",
    "02_valid_conditional_aggregation": "PASS",
    "03_bug_left_join_fanout": "FAIL",
    "04_bug_not_in_null_trap": "FAIL",
}


@pytest.fixture(scope="module")
def results():
    from tests.conftest import EXAMPLES
    return {n: verify_files(EXAMPLES / n / "old.sql", EXAMPLES / n / "new.sql", EXAMPLES / n / "schema.json",
                            trials=200, seed=1234) for n in EXPECTED}


@pytest.mark.parametrize("name", list(EXPECTED))
def test_expected_verdict(results, name):
    r = results[name]
    assert r.verdict == EXPECTED[name]
    if r.verdict == "PASS":
        assert all(s.status == "PASS" for s in r.invariants)
        assert all(s.checked == r.metadata["total_trials"] for s in r.invariants)
        assert r.counterexample is None


def test_fanout_counterexample(results):
    r = results["03_bug_left_join_fanout"]
    st = {s.id: s.status for s in r.invariants}
    assert st == {1: "FAIL", 2: "FAIL", 3: "FAIL", 4: "PASS", 5: "FAIL", 6: "FAIL"}
    ce = r.counterexample
    assert ce["minimal_rows"] == 3
    assert len(ce["tables"]["orders"]["rows"]) == 1 and len(ce["tables"]["loyalty_tiers"]["rows"]) == 2
    assert len(ce["old_result"]["rows"]) == 1 and len(ce["new_result"]["rows"]) == 2
    text = " ".join(ce["explanation"])
    assert "loyalty_tiers" in text and "LEFT JOIN" in text and "+100%" in text


def test_not_in_counterexample(results):
    r = results["04_bug_not_in_null_trap"]
    st = {s.id: s.status for s in r.invariants}
    assert st[1] == "FAIL" and st[5] == "FAIL" and st[6] == "FAIL" and st[2] == "PASS"
    ce = r.counterexample
    assert ce["minimal_rows"] == 2
    refunds = ce["tables"]["refunds"]
    ci = refunds["columns"].index("customer_id")
    assert [row[ci] for row in refunds["rows"]] == [None]
    assert ce["new_result"]["rows"] == [] and len(ce["old_result"]["rows"]) == 1
    assert "NOT IN" in " ".join(ce["explanation"]) and "NULL" in " ".join(ce["explanation"])


def test_nullable_amount_makes_scenario_2_fail(examples):
    """Sanity check from the scenario README: with nullable amounts the CASE/COALESCE rewrite is NOT equivalent."""
    import json

    from sql_pdd.schema import schema_from_dict
    from sql_pdd.verifier import verify
    d = examples / "02_valid_conditional_aggregation"
    raw = json.loads((d / "schema.json").read_text())
    raw["tables"]["payments"]["columns"]["amount"]["nullable"] = True
    r = verify((d / "old.sql").read_text(), (d / "new.sql").read_text(), schema_from_dict(raw), trials=100, seed=1)
    assert r.verdict == "FAIL"
