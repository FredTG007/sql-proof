-- models/marts/winback_audience.sql (after, "AI refactor": simplify NOT EXISTS to NOT IN)
select
    c.customer_id,
    c.email,
    c.lifetime_value
from {{ ref('customers') }} c
where c.customer_id not in (
    select customer_id
    from {{ ref('refunds') }}
)
