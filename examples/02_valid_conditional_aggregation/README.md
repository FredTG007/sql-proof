# Scenario 2 — valid refactor: CASE WHEN pivot → FILTER conditional aggregation, HAVING → WHERE

**Story.** The payment pivot used `SUM(CASE WHEN method = … THEN amount ELSE 0 END)` per
payment method and filtered out the `NULL` order bucket in `HAVING`. The refactor switches to
`COALESCE(SUM(amount) FILTER (WHERE …), 0)` and moves the group-key filter into `WHERE`, so
the `NULL` bucket is never aggregated.

**Why it is safe.** `payments.amount` is declared `NOT NULL`, so the old `ELSE 0` branch and the
new `COALESCE(…, 0)` agree for every group (with nullable amounts they would differ on groups
whose matching amounts are all `NULL` — try flipping `nullable` to see sql-proof catch it).
Filtering on a grouping key before or after aggregation is equivalent. Case/whitespace variants of
`'credit_card'` (mined from the SQL) are generated to make sure both versions match the same rows.

**Expected verdict:** `PASS` on all 6 invariants.
