# Scenario 1 — valid refactor: correlated subquery → aggregated CTE + join

**Story.** `customer_lifetime_value` was written with a correlated scalar subquery (one
`SUM` per customer) plus an `IN (subquery)` filter. A performance refactor collapses both
into a single `completed_orders` CTE that aggregates once, then inner-joins it to `customers`.

**Why it is safe.** `customers.customer_id` is the primary key, so the join cannot fan out;
customers without completed orders are dropped by both the `IN` filter and the inner join;
`NULL` `orders.customer_id` values never match in either version; and `SUM` over only-`NULL`
amounts is `NULL` in both.

**Expected verdict:** `PASS` on all 6 invariants.
