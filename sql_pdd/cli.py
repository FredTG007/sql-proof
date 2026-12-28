"""Command-line interface: ``sql-proof verify`` and ``sql-proof demo``."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from . import __version__
from .certificate import write_certificate
from .dbt import TemplateError
from .engine import QueryError
from .schema import SchemaError
from .sqlast import SQLParseError
from .verifier import VerificationResult, verify_files

EXIT_PASS, EXIT_FAIL, EXIT_ERROR = 0, 1, 2

SCENARIOS = [
    ("01_valid_correlated_subquery_to_cte", "Valid: correlated subquery → aggregated CTE + join", "PASS"),
    ("02_valid_conditional_aggregation", "Valid: CASE WHEN pivot → FILTER aggregation, HAVING → WHERE", "PASS"),
    ("03_bug_left_join_fanout", "Bug: EXISTS → LEFT JOIN fanout inflates revenue", "FAIL"),
    ("04_bug_not_in_null_trap", "Bug: NOT EXISTS → NOT IN NULL trap", "FAIL"),
]
PASS_SCENARIO = "01_valid_correlated_subquery_to_cte"
FAIL_SCENARIO = "03_bug_left_join_fanout"


class _Style:
    def __init__(self, enabled: bool):
        self.on = enabled

    def __call__(self, text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.on else text


def _style() -> _Style:
    return _Style(sys.stdout.isatty() and os.environ.get("NO_COLOR") is None)


def _title_for(old_path: Path) -> str | None:
    readme = old_path.parent / "README.md"
    if readme.exists():
        for line in readme.read_text(encoding="utf-8").splitlines():
            if line.startswith("# "):
                return line[2:].strip()
    return None


def print_report(r: VerificationResult, html_path: Path | None, s: _Style) -> None:
    d = r.to_dict()
    col = "32;1" if r.passed else "31;1"
    print()
    print(s(f"  sql-proof {__version__}", "2") + "  " + (d.get("title") or ""))
    print("  " + s(f" {r.verdict} ", f"{col};7") + "  " + d["summary"])
    m = d["metadata"]
    print(s(f"  {m['total_trials']} databases ({m['deterministic_trials']} adversarial + {m['random_trials']} random), "
            f"seed {m['seed']}, {m['runtime_seconds']:.2f}s", "2"))
    print()
    for inv in d["invariants"]:
        st = inv["status"]
        c = {"PASS": "32", "FAIL": "31", "N/A": "33"}[st]
        line = f"  {s(f'{st:>4}', c + ';1')}  #{inv['id']} {inv['name']:<42} {inv['trials_failed']:>3}/{inv['trials_checked']:<3} failed"
        print(line)
        if inv["first_failure"]:
            ff = inv["first_failure"]
            print(s(f"          first failure: trial #{ff['trial']} ({ff['category']}): {ff['detail']}", "2"))
    ce = d.get("counterexample")
    if ce:
        print()
        print(s(f"  Minimal counterexample ({ce['minimal_rows']} rows, shrunk from {ce['original_rows']}):", "1"))
        for t, td in ce["tables"].items():
            if td["rows"]:
                print(f"    {t}({', '.join(td['columns'])})")
                for row in td["rows"]:
                    print("      " + ", ".join("NULL" if v is None else repr(v) if isinstance(v, str) else str(v) for v in row))
        for line in ce["explanation"]:
            print("  • " + line)
    for w in d.get("warnings", []):
        print(s(f"  ⚠ {w}", "33"))
    if html_path:
        print()
        print(f"  certificate: {html_path}")
        print(f"               {html_path.with_suffix('.json')}")
    print()


def cmd_verify(a: argparse.Namespace) -> int:
    s = _style()
    try:
        for p in (a.old, a.new, a.schema):
            if not Path(p).is_file():
                raise FileNotFoundError(p)
        r = verify_files(a.old, a.new, a.schema, trials=a.trials, seed=a.seed, dialect=a.dialect,
                         do_shrink=not a.no_shrink, title=a.title or _title_for(Path(a.old)))
    except FileNotFoundError as e:
        print(f"sql-proof: error: file not found: {e}", file=sys.stderr)
        return EXIT_ERROR
    except (SchemaError, SQLParseError, TemplateError, QueryError) as e:
        print(f"sql-proof: error: {e}", file=sys.stderr)
        return EXIT_ERROR
    cert = r.to_dict()
    html_path, _ = write_certificate(cert, a.out)
    if a.json:
        print(json.dumps(cert, indent=2, ensure_ascii=False))
    elif not a.quiet:
        print_report(r, html_path, s)
    return EXIT_PASS if r.passed else EXIT_FAIL


def _find_examples(explicit: str | None) -> Path | None:
    here = Path(__file__).resolve().parent
    # cwd, then a source checkout (repo-root examples/), then the copy bundled in the wheel.
    cands = [Path(explicit)] if explicit else [Path.cwd() / "examples", here.parent / "examples", here / "examples"]
    for c in cands:
        if c.is_dir():
            return c
    return None


def cmd_demo(a: argparse.Namespace) -> int:
    s = _style()
    ex = _find_examples(a.examples)
    if ex is None:
        print("sql-proof: error: examples/ directory not found (use --examples DIR)", file=sys.stderr)
        return EXIT_ERROR
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    summary = {"tool": f"sql-proof {__version__}", "seed": a.seed, "random_trials": a.trials, "scenarios": []}
    all_ok = True
    for name, title, expected in SCENARIOS:
        d = ex / name
        if not d.is_dir():
            print(f"sql-proof: error: scenario {d} missing", file=sys.stderr)
            return EXIT_ERROR
        try:
            r = verify_files(d / "old.sql", d / "new.sql", d / "schema.json", trials=a.trials, seed=a.seed, title=title)
        except (SchemaError, SQLParseError, TemplateError, QueryError) as e:
            print(f"sql-proof: error in {name}: {e}", file=sys.stderr)
            return EXIT_ERROR
        cert = r.to_dict()
        sdir = out / f"scenario_{name}"
        hp, jp = write_certificate(cert, sdir)
        ok = r.verdict == expected
        all_ok &= ok
        ce = cert.get("counterexample")
        summary["scenarios"].append({
            "name": name, "title": title, "expected_verdict": expected, "verdict": r.verdict, "as_expected": ok,
            "invariants": {f"{i['id']}_{i['key']}": {"status": i["status"], "checked": i["trials_checked"], "failed": i["trials_failed"]}
                           for i in cert["invariants"]},
            "trials": {"total": cert["metadata"]["total_trials"], "deterministic": cert["metadata"]["deterministic_trials"],
                       "random": cert["metadata"]["random_trials"], "skipped": cert["metadata"]["skipped_trials"]},
            "counterexample_rows": ({"original": ce["original_rows"], "minimal": ce["minimal_rows"],
                                     "per_table": {t: len(v["rows"]) for t, v in ce["tables"].items()}} if ce else None),
            "explanation": ce["explanation"] if ce else [],
            "runtime_seconds": cert["metadata"]["runtime_seconds"],
            "certificate_html": str(hp), "certificate_json": str(jp),
        })
        mark = s("✓", "32;1") if ok else s("✗", "31;1")
        vcol = "32;1" if r.verdict == "PASS" else "31;1"
        extra = f"  minimal counterexample: {ce['minimal_rows']} rows" if ce else ""
        print(f"  {mark} {s(r.verdict, vcol)}  {title}  ({cert['metadata']['runtime_seconds']:.1f}s){extra}")
        if name == FAIL_SCENARIO:
            shutil.copyfile(hp, out / "proof_certificate_fail.html")
            shutil.copyfile(jp, out / "proof_certificate_fail.json")
        if name == PASS_SCENARIO:
            shutil.copyfile(hp, out / "proof_certificate_pass.html")
            shutil.copyfile(jp, out / "proof_certificate_pass.json")
    summary["all_as_expected"] = all_ok
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\n  wrote {out / 'summary.json'} and per-scenario certificates under {out}/")
    return EXIT_PASS if all_ok else EXIT_FAIL


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sql-proof", description="Prove (within a bound) that a refactored SQL / dbt query is "
                                "semantically equivalent to the original — or print the minimal counterexample database.")
    p.add_argument("--version", action="version", version=f"sql-proof {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    v = sub.add_parser("verify", help="verify old.sql vs new.sql")
    v.add_argument("old")
    v.add_argument("new")
    v.add_argument("--schema", required=True, help="schema.json describing tables, keys and output grain")
    v.add_argument("--trials", type=int, default=200, help="randomized trials in addition to the adversarial suite (default 200)")
    v.add_argument("--seed", type=int, default=1234, help="random seed (default 1234)")
    v.add_argument("--out", default="sql-proof-out", help="output directory for proof_certificate.html/.json")
    v.add_argument("--dialect", default="duckdb", help="SQL dialect of the inputs (transpiled to DuckDB via sqlglot)")
    v.add_argument("--title", default=None, help="title shown on the certificate")
    v.add_argument("--no-shrink", action="store_true", help="skip counterexample shrinking")
    v.add_argument("--json", action="store_true", help="print the certificate JSON to stdout")
    v.add_argument("--quiet", action="store_true", help="no terminal report")
    v.set_defaults(func=cmd_verify)
    d = sub.add_parser("demo", help="run the 4 example scenarios and write proof outputs")
    d.add_argument("--out", default="proof")
    d.add_argument("--examples", default=None)
    d.add_argument("--trials", type=int, default=200)
    d.add_argument("--seed", type=int, default=1234)
    d.set_defaults(func=cmd_demo)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        a = parser.parse_args(argv)
    except SystemExit as e:  # argparse exits 2 on usage errors, 0 on --help
        return int(e.code or 0)
    if getattr(a, "trials", 0) < 0:
        print("sql-proof: error: --trials must be >= 0", file=sys.stderr)
        return EXIT_ERROR
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
