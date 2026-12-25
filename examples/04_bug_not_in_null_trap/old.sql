-- models/marts/winback_audience.sql (before)
-- Customers who have never requested a refund: eligible for the win-back campaign.
select
    c.customer_id,
    c.email,
    c.lifetime_value
from {{ ref('customers') }} c
where not exists (
    select 1
    from {{ ref('refunds') }} r
    where r.customer_id = c.customer_id
)
