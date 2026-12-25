-- models/marts/fct_orders.sql (after, "AI refactor": replace EXISTS with a LEFT JOIN for performance)
select
    o.order_id,
    o.customer_id,
    o.order_date,
    o.amount as revenue,
    lt.customer_id is not null as is_loyalty_member
from {{ ref('orders') }} o
left join {{ ref('loyalty_tiers') }} lt
    on lt.customer_id = o.customer_id
where o.status <> 'cancelled'
