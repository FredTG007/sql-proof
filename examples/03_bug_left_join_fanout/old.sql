-- models/marts/fct_orders.sql (before)
-- One row per order with recognised revenue and a loyalty-membership flag.
select
    o.order_id,
    o.customer_id,
    o.order_date,
    o.amount as revenue,
    exists (
        select 1
        from {{ ref('loyalty_tiers') }} lt
        where lt.customer_id = o.customer_id
    ) as is_loyalty_member
from {{ ref('orders') }} o
where o.status <> 'cancelled'
