import json
import shutil

from sql_pdd.cli import main


def run(args):
    return main(args)


def test_exit_0_on_pass(examples, tmp_path):
    d = examples / "02_valid_conditional_aggregation"
    code = run(["verify", str(d / "old.sql"), str(d / "new.sql"), "--schema", str(d / "schema.json"),
                "--trials", "25", "--out", str(tmp_path), "--quiet"])
    assert code == 0
    data = json.loads((tmp_path / "proof_certificate.json").read_text())
    assert data["verdict"] == "PASS"
    assert (tmp_path / "proof_certificate.html").exists()


def test_exit_1_on_fail(examples, tmp_path, capsys):
    d = examples / "04_bug_not_in_null_trap"
    code = run(["verify", str(d / "old.sql"), str(d / "new.sql"), "--schema", str(d / "schema.json"),
                "--trials", "25", "--out", str(tmp_path)])
    assert code == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "Minimal counterexample" in out


def test_exit_2_on_usage_and_sql_errors(examples, tmp_path):
    d = examples / "01_valid_correlated_subquery_to_cte"
    schema = str(d / "schema.json")
    assert run(["verify", str(d / "old.sql"), str(d / "new.sql")]) == 2               # missing --schema
    assert run(["verify", "nope.sql", str(d / "new.sql"), "--schema", schema]) == 2   # missing file
    bad = tmp_path / "bad.sql"
    bad.write_text("select from where (")
    assert run(["verify", str(d / "old.sql"), str(bad), "--schema", schema, "--out", str(tmp_path)]) == 2
    unknown = tmp_path / "unknown.sql"
    unknown.write_text("select * from no_such_table")
    assert run(["verify", str(d / "old.sql"), str(unknown), "--schema", schema, "--out", str(tmp_path)]) == 2
    badschema = tmp_path / "schema.json"
    badschema.write_text('{"tables": {"t": {"columns": {"x": {"type": "BLOB_OF_DOOM"}}}}}')
    assert run(["verify", str(d / "old.sql"), str(d / "new.sql"), "--schema", str(badschema)]) == 2
    badschema.write_text("{not json")
    assert run(["verify", str(d / "old.sql"), str(d / "new.sql"), "--schema", str(badschema)]) == 2
    jinja = tmp_path / "jinja.sql"
    jinja.write_text("select * from {{ var('x') }}")
    assert run(["verify", str(d / "old.sql"), str(jinja), "--schema", schema]) == 2


def test_json_flag_prints_certificate(examples, tmp_path, capsys):
    d = examples / "03_bug_left_join_fanout"
    code = run(["verify", str(d / "old.sql"), str(d / "new.sql"), "--schema", str(d / "schema.json"),
                "--trials", "10", "--out", str(tmp_path), "--json"])
    assert code == 1
    assert json.loads(capsys.readouterr().out)["verdict"] == "FAIL"


def test_demo_command(examples, tmp_path):
    ex = tmp_path / "examples"
    shutil.copytree(examples, ex)
    out = tmp_path / "proof"
    assert run(["demo", "--examples", str(ex), "--out", str(out), "--trials", "20"]) == 0
    summary = json.loads((out / "summary.json").read_text())
    assert summary["all_as_expected"] is True and len(summary["scenarios"]) == 4
    for f in ("proof_certificate_fail.html", "proof_certificate_fail.json", "proof_certificate_pass.html", "proof_certificate_pass.json"):
        assert (out / f).exists()
    assert json.loads((out / "proof_certificate_fail.json").read_text())["verdict"] == "FAIL"
    assert len(list(out.glob("scenario_*/proof_certificate.html"))) == 4
