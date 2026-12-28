# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the
project uses [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-28

Initial public release.

### Added

- `sql-proof verify OLD NEW --schema schema.json`: bounded adversarial verification that a
  refactored SQL / dbt query is semantically equivalent to the original, run on DuckDB.
- Deterministic adversarial database suite (empty and single-row tables, NULL and duplicate
  join keys, many-to-many explosions, orphan foreign keys, NULL / negative / zero metrics,
  boundary dates, same-day ties, Unicode strings, case/whitespace variants of mined literals,
  max-size tables) plus `--trials` seeded random databases.
- Six invariants: row-count conservation, zero join fanout / grain preservation, primary-key
  uniqueness of the output grain, non-null contract preservation, SUM conservation of numeric
  output columns, and NULL-safe row-by-row equivalence with float tolerance.
- Delta-debugging shrinker that reduces a failing database to a minimal counterexample, with a
  plain-English root-cause explanation (duplicate join keys, NULL in a `NOT IN` subquery,
  orphans under an `INNER JOIN`).
- Self-contained proof certificate (`proof_certificate.html` + `.json`) with the minimal
  tables, old vs new results, a clause-level sqlglot diff, adversarial coverage and run
  metadata (seed, trial counts, engine versions, runtime, SHA-256 of the inputs).
- `schema.json` format: column types, nullability, primary and foreign keys, enum value hints,
  `output_grain` (inferred when absent) and `float_tolerance`.
- dbt support for `{{ ref() }}`, `{{ source() }}`, `{{ config() }}` and `{# #}` comments;
  other Jinja is rejected.
- Other dialects transpiled to DuckDB via sqlglot (`--dialect`).
- `sql-proof demo`: runs the four bundled example scenarios (two valid refactors, two buggy
  ones) and writes certificates plus `summary.json`. The examples ship inside the wheel.
- Exit codes: `0` PASS, `1` FAIL (counterexample found), `2` usage, schema or SQL error.

[0.1.0]: https://github.com/FredTG007/sql-proof/releases/tag/v0.1.0
