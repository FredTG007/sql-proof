import pytest

from sql_pdd import sqlast
from sql_pdd.dbt import resolve_jinja


def tree(sql):
    return sqlast.parse(resolve_jinja(sql))


def test_parse_error_and_non_select():
    with pytest.raises(sqlast.SQLParseError):
        sqlast.parse("select from where (")
    with pytest.raises(sqlast.SQLParseError):
        sqlast.parse("delete from t")


def test_clause_diff_join_added_and_type_changed():
    old = tree("select o.id from orders o join customers c on c.id = o.cid where o.x > 1")
    new = tree("select o.id from orders o left join customers c on c.id = o.cid left join tiers t on t.cid = o.cid where o.x >= 1")
    d = sqlast.clause_diff(old, new)
    joins = [x for x in d if x["clause"] == "JOIN"]
    assert any(x["change"] == "changed" and x["key"] == "customers" and "LEFT JOIN" in x["note"] for x in joins)
    assert any(x["change"] == "added" and x["key"] == "tiers" for x in joins)
    wh = {(x["change"], x["old"] or x["new"]) for x in d if x["clause"] == "WHERE predicate"}
    assert ("removed", "o.x > 1") in wh and ("added", "o.x >= 1") in wh


def test_clause_diff_ctes_group_by_having_subqueries(examples):
    for name in ("01_valid_correlated_subquery_to_cte", "04_bug_not_in_null_trap"):
        d = examples / name
        diff = sqlast.clause_diff(tree((d / "old.sql").read_text()), tree((d / "new.sql").read_text()))
        clauses = {(x["clause"], x["change"]) for x in diff}
        if name.startswith("01"):
            assert ("CTE", "added") in clauses and ("GROUP BY", "added") in clauses
            assert ("Subquery predicate", "removed") in clauses
        else:
            notes = [x.get("note", "") for x in diff if x["clause"] == "Subquery predicate"]
            assert any("NULL" in n for n in notes)


def test_grain_inference(rich_schema):
    g, src = sqlast.infer_grain(tree("select customer_id, sum(amount) from orders group by customer_id"), rich_schema)
    assert g == ["customer_id"] and "GROUP BY" in src
    g, src = sqlast.infer_grain(tree("select status, count(*) from orders group by 1"), rich_schema)
    assert g == ["status"]
    g, src = sqlast.infer_grain(tree("select o.order_id as id, o.amount from orders o"), rich_schema)
    assert g == ["id"] and "primary key" in src
    g, _ = sqlast.infer_grain(tree("select amount from orders"), rich_schema)
    assert g is None


def test_literal_mining_and_order_keys():
    t = tree("select id, d from t where s = 'paid' and n > 10 and d >= date '2024-03-01' order by id limit 5")
    lits = sqlast.mine_literals(t)
    assert lits.strings == ["paid"] and [int(x) for x in lits.numbers] == [10]
    assert [d.isoformat() for d in lits.dates] == ["2024-03-01"]
    assert sqlast.order_keys(t) == ["id"]
    assert sqlast.order_keys(tree("select id from t")) is None


def test_transpile_from_other_dialect():
    out = sqlast.to_duckdb("SELECT TOP 3 id FROM t", "tsql")
    assert "LIMIT 3" in out.upper()
