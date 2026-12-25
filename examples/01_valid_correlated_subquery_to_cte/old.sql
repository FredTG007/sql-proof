-- models/marts/customer_lifetime_value.sql (before)
-- Customers with at least one completed order and their completed-order lifetime value.
select
    c.customer_id,
    c.email,
    (
        select sum(o.amount)
        from {{ ref('orders') }} o
        where o.customer_id = c.customer_id
          and o.status = 'completed'
    ) as lifetime_value
from {{ ref('customers') }} c
where c.customer_id in (
    select customer_id
    from {{ ref('orders') }}
    where status = 'completed'
)
