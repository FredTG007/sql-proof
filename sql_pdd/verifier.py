"""Orchestration: generate databases, run both queries, check invariants, shrink."""

from __future__ import annotations

import datetime as dt
import hashlib
import math
import platform
import time
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from . import __version__
from .dbt import resolve_jinja
from .engine import QueryError, build_connection, engine_versions, run_pair, run_query
from .explain import explain
from .generator import GeneratedDB, deterministic_suite, random_trials
from .invariants import INVARIANTS, CheckContext, evaluate, multiset_diff, row_sort_key
from .schema import Schema, load_schema
from .shrink import shrink
from . import sqlast


def jsonable(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return str(v)
        return v
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (dt.date, dt.datetime, dt.time)):
        return v.isoformat(sep=" ") if isinstance(v, dt.datetime) else v.isoformat()
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    return repr(v)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class InvariantStat:
    id: int
    key: str
    name: str
    description: str
    checked: int = 0
    failed: int = 0
    not_applicable: int = 0
    first_failure: dict | None = None

    @property
    def status(self) -> str:
        if self.failed:
            return "FAIL"
        if self.checked == 0:
            return "N/A"
        return "PASS"


@dataclass
class VerificationResult:
    verdict: str
    invariants: list[InvariantStat]
    metadata: dict
    inputs: dict
    grain: dict
    columns: dict
    clause_diff: list[dict]
    coverage: dict
    counterexample: dict | None = None
    title: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.verdict == "PASS"

    def to_dict(self) -> dict:
        return jsonable({
            "tool": {"name": "sql-proof", "version": __version__},
            "title": self.title,
            "verdict": self.verdict,
            "summary": self.summary_line(),
            "method": ("Bounded adversarial verification: the old and new queries are executed on a deterministic "
                       "suite of edge-case databases plus seeded randomized databases (0-6 rows per table); six "
                       "invariants are checked on every database. This is evidence within the tested bound, not an "
                       "SMT/theorem-prover proof of equivalence for all databases."),
            "invariants": [{
                "id": s.id, "key": s.key, "name": s.name, "description": s.description, "status": s.status,
                "trials_checked": s.checked, "trials_failed": s.failed, "trials_not_applicable": s.not_applicable,
                "first_failure": s.first_failure,
            } for s in self.invariants],
            "counterexample": self.counterexample,
            "clause_diff": self.clause_diff,
            "grain": self.grain,
            "columns": self.columns,
            "coverage": self.coverage,
            "inputs": self.inputs,
            "metadata": self.metadata,
            "warnings": self.warnings,
        })

    def summary_line(self) -> str:
        n = self.metadata.get("total_trials", 0)
        failed = [s for s in self.invariants if s.status == "FAIL"]
        if not failed:
            return f"All 6 invariants held on {n} databases."
        rows = self.counterexample["minimal_rows"] if self.counterexample else None
        tail = f"; minimal counterexample has {rows} row{'' if rows == 1 else 's'}." if rows is not None else "."
        return f"{len(failed)} of 6 invariants broken{tail}"


def _result_table(cols: list[str], rows: list[tuple]) -> dict:
    return {"columns": cols, "rows": sorted(rows, key=row_sort_key)}


def _prepare(sql: str, dialect: str) -> tuple[str, Any]:
    resolved = resolve_jinja(sql)
    duck = sqlast.to_duckdb(resolved, dialect)
    tree = sqlast.parse(duck, "duckdb")
    return duck, tree


def verify(old_sql: str, new_sql: str, schema: Schema, *, trials: int = 200, seed: int = 1234,
           dialect: str = "duckdb", do_shrink: bool = True, max_shrink_calls: int = 2500,
           old_path: str | None = None, new_path: str | None = None, schema_path: str | None = None,
           schema_text: str | None = None, title: str | None = None) -> VerificationResult:
    t0 = time.perf_counter()
    started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    old_duck, old_tree = _prepare(old_sql, dialect)
    new_duck, new_tree = _prepare(new_sql, dialect)

    # Baseline: both queries must bind/execute on an empty database (catches typos, unknown tables).
    con = build_connection(schema, {})
    try:
        for label, q in (("old", old_duck), ("new", new_duck)):
            r = run_query(con, q)
            if not r.ok:
                raise QueryError(f"{label} query fails on an empty database: {r.error}")
    finally:
        con.close()

    warnings: list[str] = []
    if schema.output_grain:
        grain, grain_src = schema.output_grain, "declared in schema.json (output_grain)"
    else:
        grain, grain_src = sqlast.infer_grain(old_tree, schema)
        if not grain:
            warnings.append("No output grain declared or inferable: invariant 2 compares full-row multiplicity and invariant 3 is not applicable.")
    ctx = CheckContext(grain=grain, order_keys=sqlast.order_keys(old_tree),
                       new_ordered=sqlast.order_keys(new_tree) is not None, tolerance=schema.float_tolerance)

    lits = sqlast.mine_literals(old_tree, new_tree)
    suite = deterministic_suite(schema, lits, seed)
    dbs: list[GeneratedDB] = suite + random_trials(schema, lits, trials, seed, start=len(suite))

    stats = [InvariantStat(i, k, n, d) for i, k, n, d in INVARIANTS]
    failing: list[tuple[GeneratedDB, set[int]]] = []
    skipped = 0
    coverage = Counter()
    old_cols: list[str] = []
    new_cols: list[str] = []
    mismatch = None
    old_violates_grain = 0
    for g in dbs:
        coverage[g.category] += 1
        o, n = run_pair(schema, g.tables, old_duck, new_duck)
        if not o.ok and not n.ok:
            skipped += 1
            continue
        if o.ok and not old_cols:
            old_cols = o.columns
        if n.ok and not new_cols:
            new_cols = n.columns
        checks = evaluate(o, n, ctx)
        bad = set()
        for c in checks:
            s = stats[c.inv - 1]
            if c.passed is None:
                s.not_applicable += 1
                if c.inv == 3 and c.data.get("old_violates"):
                    old_violates_grain += 1
                continue
            s.checked += 1
            if not c.passed:
                s.failed += 1
                bad.add(c.inv)
                if s.first_failure is None:
                    s.first_failure = {"trial": g.trial, "category": g.category, "detail": c.detail}
                if c.inv == 6 and c.data.get("mismatch"):
                    mismatch = c.data["mismatch"]
        if bad:
            failing.append((g, bad))
    if old_violates_grain:
        warnings.append(f"The old query itself violates the output grain on {old_violates_grain} database(s); "
                        f"invariant 3 was not applicable there.")
    if skipped:
        warnings.append(f"{skipped} database(s) skipped because both queries raised runtime errors.")

    counterexample = None
    if failing:
        best_size = max(len(b) for _, b in failing)
        g, target = min(((g, b) for g, b in failing if len(b) == best_size), key=lambda x: (x[0].total_rows, x[0].trial))

        def still_fails(tables: dict) -> bool:
            o, n = run_pair(schema, tables, old_duck, new_duck)
            if not o.ok and not n.ok:
                return False
            bad = {c.inv for c in evaluate(o, n, ctx) if c.passed is False}
            return target <= bad

        if do_shrink:
            minimal, sstats = shrink(schema, g.tables, still_fails, max_calls=max_shrink_calls)
        else:
            from .shrink import ShrinkStats, total_rows
            minimal, sstats = g.tables, ShrinkStats(original_rows=total_rows(g.tables), minimal_rows=total_rows(g.tables))
        o, n = run_pair(schema, minimal, old_duck, new_duck)
        checks = evaluate(o, n, ctx)
        from .invariants import align
        if o.ok and n.ok:
            a = align(o, n)
            missing, extra = multiset_diff(a.old_rows, a.new_rows, schema.float_tolerance)
        else:
            missing, extra = [], []
        expl = explain(schema, minimal, checks, o.columns, o.rows, n.rows,
                       sqlast.joins(old_tree), sqlast.joins(new_tree),
                       sqlast.not_in_subqueries(new_tree), sqlast.not_in_subqueries(old_tree))
        counterexample = {
            "source_trial": {"trial": g.trial, "category": g.category},
            "target_invariants": sorted(target),
            "original_rows": sstats.original_rows,
            "minimal_rows": sstats.minimal_rows,
            "shrink_predicate_calls": sstats.predicate_calls,
            "shrink_accepted_steps": sstats.accepted_steps,
            "shrink_budget_exhausted": sstats.budget_exhausted,
            "tables": {t: {"columns": schema.tables[t].column_names, "rows": rows} for t, rows in minimal.items()},
            "old_result": _result_table(o.columns, o.rows) | ({"error": o.error} if o.error else {}),
            "new_result": _result_table(n.columns, n.rows) | ({"error": n.error} if n.error else {}),
            "missing_in_new": missing,
            "extra_in_new": extra,
            "checks": [{"invariant": c.inv, "status": "N/A" if c.passed is None else ("PASS" if c.passed else "FAIL"),
                        "detail": c.detail} for c in checks],
            "explanation": expl,
        }

    runtime = time.perf_counter() - t0
    verdict = "FAIL" if failing else "PASS"
    meta = {
        "seed": seed, "random_trials": trials, "deterministic_trials": len(suite), "total_trials": len(dbs),
        "skipped_trials": skipped, "dialect": dialect, "execution_engine": "duckdb (in-memory)",
        "engine_versions": engine_versions() | {"sql-proof": __version__},
        "runtime_seconds": round(runtime, 3), "started_at": started, "platform": platform.platform(),
        "constraints": {"primary_keys_enforced": schema.enforce_primary_keys,
                        "foreign_keys_enforced": schema.enforce_foreign_keys},
    }
    inputs = {
        "old": {"path": old_path, "sha256": sha256(old_sql), "sql": old_sql, "executed_sql": old_duck},
        "new": {"path": new_path, "sha256": sha256(new_sql), "sql": new_sql, "executed_sql": new_duck},
        "schema": {"path": schema_path, "sha256": sha256(schema_text) if schema_text else None,
                   "tables": {t: {"columns": {c.name: {"type": c.type, "nullable": c.nullable} for c in tb.columns},
                                  "primary_key": tb.primary_key,
                                  "foreign_keys": [f"{','.join(f.columns)} -> {f.ref_table}.{','.join(f.ref_columns)}"
                                                   for f in tb.foreign_keys]}
                              for t, tb in schema.tables.items()}},
    }
    return VerificationResult(
        verdict=verdict, invariants=stats, metadata=meta, inputs=inputs,
        grain={"columns": grain, "source": grain_src},
        columns={"old": old_cols, "new": new_cols, "mismatch": mismatch},
        clause_diff=sqlast.clause_diff(old_tree, new_tree),
        coverage={"categories": dict(coverage),
                  "literals_mined": {"strings": lits.strings, "numbers": [str(x) for x in lits.numbers],
                                     "dates": [d.isoformat() for d in lits.dates]}},
        counterexample=jsonable(counterexample) if counterexample else None,
        title=title, warnings=warnings,
    )


def verify_files(old_path: str | Path, new_path: str | Path, schema_path: str | Path, **kw) -> VerificationResult:
    old_sql = Path(old_path).read_text(encoding="utf-8")
    new_sql = Path(new_path).read_text(encoding="utf-8")
    schema_text = Path(schema_path).read_text(encoding="utf-8")
    schema = load_schema(schema_path)
    return verify(old_sql, new_sql, schema, old_path=str(old_path), new_path=str(new_path),
                  schema_path=str(schema_path), schema_text=schema_text, **kw)
