# sql-proof — proof-driven verification for SQL & dbt refactors

`sql-proof` checks whether a refactored query is **semantically equivalent** to the original.
It generates hundreds of small adversarial databases, runs both queries on each one in DuckDB,
checks six invariants, and when the refactor is wrong it **shrinks the failing database to a
minimal counterexample** (usually 2–3 rows) and explains in plain English what broke.

The idea comes from GitHub Next's PDD Kit (prompt-driven development with property
verification), applied to the "an AI rewrote my dbt model, is it still correct?" problem.

```
$ sql-proof verify old.sql new.sql --schema schema.json
   FAIL   5 of 6 invariants broken; minimal counterexample has 3 rows.
  233 databases (33 adversarial + 200 random), seed 1234, 2.9s

  FAIL  #1 Row-count conservation                      40/233 failed
  FAIL  #2 Zero join fanout / grain preservation       40/233 failed
  FAIL  #3 Primary-key uniqueness of output grain      40/233 failed
  PASS  #4 Non-null contract preservation               0/233 failed
  FAIL  #5 Financial / metric sum conservation         27/233 failed
  FAIL  #6 Row-by-row semantic equivalence             40/233 failed

  Minimal counterexample (3 rows, shrunk from 6):
    orders(order_id, customer_id, order_date, status, amount)
      1, 1, '2024-01-01', 'completed', '1.00'
    loyalty_tiers(customer_id, tier, valid_from)
      1, 'silver', '2024-01-01'
      1, 'silver', '2024-01-02'
  • customer_id = 1 has 2 rows in `loyalty_tiers`, so the LEFT JOIN on `loyalty_tiers` emits
    order_id = 1 2 times instead of once — the join fans out because `loyalty_tiers.customer_id` is not unique.
  • Metric drift: SUM(revenue) is 1.00 in the old output but 2.00 in the new output (+100%).
```

It also writes a self-contained **proof certificate** (`proof_certificate.html` + `.json`).

| Failing refactor certificate (counterexample + diff) | Passing refactor certificate |
|---|---|
| ![Failing proof certificate preview](docs/certificate_preview.png) | ![Passing proof certificate preview](docs/certificate_pass_preview.png) |

## What is proven, and what isn't

This is **bounded adversarial verification**, not a formal proof.

* ✅ A `FAIL` is definitive. The counterexample is a real database on which the two queries
  return different results. You can paste it into any SQL engine and reproduce it.
* ⚠️ A `PASS` means no counterexample turned up among the generated databases (a deterministic
  edge-case suite plus N seeded random databases, 0–6 rows per table). That is strong evidence
  for the bug classes that show up in small data (NULLs, duplicates, empty tables, orphans,
  ties), but it is **not** an SMT or theorem-prover proof of equivalence over all databases. A
  difference that only appears with more than 6 rows in a table, or with values outside the
  generated pools, can be missed.
* Queries run on **DuckDB**. Inputs in other dialects are transpiled with sqlglot
  (`--dialect snowflake`, …). Warehouse-specific semantics that the transpiler doesn't
  reproduce exactly are out of scope.
* Non-deterministic SQL (`random()`, `now()`, `LIMIT` without a total `ORDER BY`) can cause
  false failures.

## Quickstart

Install the `sql-proof` package (dependencies: `duckdb`, `sqlglot`):

```bash
git clone https://github.com/FredTG007/sql-proof.git
cd sql-proof
pip install .                 # or: pip install -e ".[dev]" for development
```

Run the built-in examples or verify your own SQL files:

```bash
sql-proof demo                # runs the 4 example scenarios, writes proof/
sql-proof verify examples/03_bug_left_join_fanout/old.sql \
                 examples/03_bug_left_join_fanout/new.sql \
                 --schema examples/03_bug_left_join_fanout/schema.json \
                 --trials 200 --seed 1234 --out out/
open out/proof_certificate.html
```

Exit codes: `0` PASS (all invariants hold), `1` FAIL (counterexample found), `2` usage, schema, or SQL error.

Options: `--trials N` (random databases on top of the adversarial suite, default 200),
`--seed S` (default 1234, fully reproducible), `--out DIR`, `--dialect duckdb`, `--title`,
`--no-shrink`, `--json` (print the certificate JSON), `--quiet`.

## schema.json

```json
{
  "tables": {
    "customers": {
      "columns": {
        "customer_id": {"type": "INTEGER", "nullable": false},
        "email": {"type": "VARCHAR"}
      },
      "primary_key": ["customer_id"]
    },
    "orders": {
      "columns": {
        "order_id":    {"type": "INTEGER", "nullable": false},
        "customer_id": {"type": "INTEGER"},
        "status":      {"type": "VARCHAR", "values": ["completed", "cancelled"]},
        "amount":      {"type": "DECIMAL(12,2)"}
      },
      "primary_key": ["order_id"],
      "foreign_keys": [{"columns": ["customer_id"], "references": {"table": "customers", "columns": ["customer_id"]}}]
    }
  },
  "output_grain": ["order_id"],
  "constraints": {"enforce_primary_keys": true, "enforce_foreign_keys": false},
  "float_tolerance": 1e-9
}
```

* Types: integer family, `DECIMAL(p,s)`/`NUMERIC`, `DOUBLE`/`FLOAT`, `VARCHAR`/`TEXT`, `DATE`, `TIMESTAMP`, `BOOLEAN`.
* `nullable` defaults to `true`, except for primary-key columns.
* `foreign_keys` also accepts the shorthand `{"customer_id": "customers.customer_id"}`.
* `values` (optional) are hints for enum-like columns. String, number, and date literals in
  the SQL are also mined automatically and added to the value pools, along with case and
  whitespace variants.
* Declared primary keys and `NOT NULL` are respected. Foreign keys are **not** enforced by default,
  because warehouses rarely enforce them and orphan rows are exactly what separates `LEFT` from `INNER` joins.
* `output_grain`: the columns that should uniquely identify an output row. If it's absent, the grain is
  inferred from the old query's `GROUP BY`, its `SELECT DISTINCT`, or the primary key of the driving table.

**dbt support.** `{{ ref('x') }}` and `{{ ref('pkg','x') }}` resolve to `x`.
`{{ source('src','tbl') }}` resolves to `tbl`. `{{ config(...) }}` and `{# #}` are removed.
Any other Jinja is rejected with exit code 2.

## How it works

1. **Parse.** dbt Jinja is resolved, the SQL is parsed and transpiled with sqlglot, and both
   queries must bind on an empty database (this catches typos and unknown tables, exit 2).
2. **Generate databases.**
   * A deterministic adversarial suite, two seeded variants per category: empty database,
     each table empty, single-row tables, NULL join keys, duplicate join keys, many-to-many
     explosions (both sides repeat the key), orphan foreign keys, NULL metrics,
     negative/zero metrics, boundary dates (leap day, month and year ends), same-day ties,
     Unicode strings (emoji, combining accents, CJK, empty, whitespace), case/whitespace
     variants of mined literals, exact literal hits, and max-size (6-row) tables.
   * On top of that, `--trials` seeded random databases that mix all of these pools.
3. **Check six invariants** on every database:

   | # | Invariant | Catches |
   |---|-----------|---------|
   | 1 | Row-count conservation | silent row drops/additions |
   | 2 | Zero join fanout / grain preservation: no grain key (or full row) appears more often than in the old output | many-to-many multiplication |
   | 3 | Primary-key uniqueness of the output grain (checked whenever the old output is unique) | broken model grain |
   | 4 | Non-null contract: columns never NULL in the old output stay non-NULL | lost `COALESCE`, outer-join NULLs |
   | 5 | SUM of every numeric (non-identifier) output column is conserved | silent revenue drift |
   | 6 | Row-by-row equivalence: NULL-safe multiset comparison with float tolerance, columns matched by name, ORDER BY respected | everything else |

4. **Shrink** the failing database that breaks the most invariants:
   * remove whole tables, then chunks of rows, then single rows (delta debugging);
   * rename integer keys to 1, 2, …;
   * simplify each value (`0`, `'a'`, `2024-01-01`, then NULL).

   A step is accepted only if the same set of invariants still fails and every declared
   constraint still holds.
5. **Explain and certify.** The minimal tables, old vs new results (extra and missing rows
   highlighted), a root-cause explanation (duplicate join keys, NULL in a `NOT IN` subquery,
   orphans under an `INNER JOIN`), a sqlglot clause-level diff, the adversarial coverage, and
   run metadata (seed, trial counts, engine versions, runtime, SHA-256 of the inputs).

## Example scenarios (`examples/`)

| Scenario | Refactor | Expected |
|---|---|---|
| `01_valid_correlated_subquery_to_cte` | correlated scalar subquery + `IN` → aggregated CTE + inner join | PASS |
| `02_valid_conditional_aggregation` | `SUM(CASE WHEN …)` pivot → `COALESCE(SUM(…) FILTER (…), 0)`, `HAVING` on a group key → `WHERE` | PASS |
| `03_bug_left_join_fanout` | "AI refactor" `EXISTS` → `LEFT JOIN loyalty_tiers` (a history table): revenue inflates | FAIL |
| `04_bug_not_in_null_trap` | "AI refactor" `NOT EXISTS` → `NOT IN (subquery)` with a nullable column: the audience disappears | FAIL |

## Development

```bash
pip install -e ".[dev]"
python -m pytest -v                        # test suite
sql-proof demo                             # writes proof/ (certificates + summary.json)
python scripts/screenshot.py               # Playwright screenshots + console-error check
```

Layout: `sql_pdd/` (`schema`, `dbt`, `sqlast`, `generator`, `engine`, `invariants`, `shrink`,
`explain`, `verifier`, `certificate`, `cli`), `tests/`, `examples/`, `docs/`, `scripts/`.

## License

MIT — see [LICENSE](LICENSE).
