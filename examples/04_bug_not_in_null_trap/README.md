# Scenario 4 — bug: the NOT IN NULL trap

**Story.** `winback_audience` selects customers who never requested a refund using
`NOT EXISTS`. A refactor "simplified" it to `customer_id NOT IN (SELECT customer_id FROM refunds)`.

**The bug.** `refunds.customer_id` is nullable (guest-checkout refunds have no customer). As soon as
one refund has a `NULL` customer, `x NOT IN (…, NULL)` is `UNKNOWN` for every `x`, so the new query
returns **zero rows** — the whole campaign audience silently disappears, with no error.

**Expected verdict:** `FAIL` — row count, lifetime-value sum and equivalence break; minimal
counterexample: 1 customer + 1 refund with a `NULL` customer_id.
