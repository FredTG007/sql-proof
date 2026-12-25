import json
import re

import pytest

from sql_pdd.certificate import render_html, write_certificate
from sql_pdd.verifier import verify_files


@pytest.fixture(scope="module")
def certs():
    from tests.conftest import EXAMPLES
    out = {}
    for key, name in (("fail", "03_bug_left_join_fanout"), ("pass", "01_valid_correlated_subquery_to_cte")):
        d = EXAMPLES / name
        out[key] = verify_files(d / "old.sql", d / "new.sql", d / "schema.json", trials=30, seed=5, title=name).to_dict()
    return out


def test_json_structure(certs, tmp_path):
    c = certs["fail"]
    for k in ("verdict", "invariants", "counterexample", "clause_diff", "metadata", "inputs", "coverage", "grain", "method"):
        assert k in c
    assert [i["id"] for i in c["invariants"]] == [1, 2, 3, 4, 5, 6]
    m = c["metadata"]
    assert m["seed"] == 5 and m["random_trials"] == 30 and m["total_trials"] == 30 + m["deterministic_trials"]
    assert {"duckdb", "sqlglot", "python", "sql-proof"} <= set(m["engine_versions"])
    assert re.fullmatch(r"[0-9a-f]{64}", c["inputs"]["old"]["sha256"])
    assert re.fullmatch(r"[0-9a-f]{64}", c["inputs"]["schema"]["sha256"])
    ce = c["counterexample"]
    assert ce["tables"] and ce["old_result"]["columns"] and ce["explanation"]
    hp, jp = write_certificate(c, tmp_path)
    assert json.loads(jp.read_text()) == json.loads(json.dumps(c))
    assert "not an SMT" in c["method"]


def test_html_fail_contents(certs):
    html = render_html(certs["fail"])
    assert html.startswith("<!DOCTYPE html>")
    assert "Certificate of Non-Equivalence" in html and 'class="stamp fail"' in html
    for name in ("Row-count conservation", "Zero join fanout", "Primary-key uniqueness", "Non-null contract",
                 "metric sum conservation", "Row-by-row semantic equivalence"):
        assert name in html
    assert "Minimal counterexample" in html and "loyalty_tiers" in html
    assert 'class="extra"' in html  # highlighted extra row in new output
    assert "Clause-level diff" in html and "LEFT JOIN" in html
    assert certs["fail"]["inputs"]["old"]["sha256"] in html


def test_html_is_self_contained(certs):
    for c in certs.values():
        html = render_html(c)
        assert "<script" not in html.lower()
        assert not re.search(r'(src|href)\s*=\s*"https?:', html)
        assert "@import" not in html and "url(" not in html
        assert "@media print" in html and "viewport" in html


def test_html_pass_contents(certs):
    html = render_html(certs["pass"])
    assert "Certificate of Semantic Equivalence" in html and 'class="stamp pass"' in html
    assert "Why the refactor breaks" not in html
    assert html.count('badge PASS') == 6


def test_html_escapes_values():
    from sql_pdd.certificate import cell
    assert cell("<b>x</b>") == "&lt;b&gt;x&lt;/b&gt;"
    assert "NULL" in cell(None) and "''" in cell("") and "␠" in cell(" a")
