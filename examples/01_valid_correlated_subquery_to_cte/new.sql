-- models/marts/customer_lifetime_value.sql (after)
-- Refactor: correlated scalar subquery + IN-subquery replaced by one aggregated CTE and an inner join.
with completed_orders as (
    select
        customer_id,
        sum(amount) as lifetime_value
    from {{ ref('orders') }}
    where status = 'completed'
    group by customer_id
)

select
    c.customer_id,
    c.email,
    co.lifetime_value
from {{ ref('customers') }} c
inner join completed_orders co
    on co.customer_id = c.customer_id
