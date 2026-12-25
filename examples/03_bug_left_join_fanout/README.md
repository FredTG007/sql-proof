# Scenario 3 — bug: LEFT JOIN fanout inflates revenue

**Story.** `fct_orders` emits one row per order with `revenue` and an `is_loyalty_member` flag
computed with `EXISTS`. An AI assistant "optimised" the `EXISTS` into a `LEFT JOIN loyalty_tiers`
and derived the flag from `lt.customer_id IS NOT NULL`.

**The bug.** `loyalty_tiers` is a *history* table — its key is `(customer_id, valid_from)` — so a
customer who moved from silver to gold has two rows. The LEFT JOIN emits each of that customer's
orders once per tier row, duplicating the order grain and doubling (tripling, …) revenue in every
downstream `SUM`.

**Expected verdict:** `FAIL` — row count, fanout, grain uniqueness, revenue sum and equivalence all
break; minimal counterexample: 1 order + 2 loyalty rows for the same customer.
