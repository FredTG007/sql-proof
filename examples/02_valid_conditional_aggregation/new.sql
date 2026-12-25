-- models/marts/order_payment_pivot.sql (after)
-- Refactor: CASE WHEN pivots -> FILTER conditional aggregation; HAVING on a group key moved to WHERE.
select
    order_id,
    coalesce(sum(amount) filter (where payment_method = 'credit_card'), 0)   as credit_card_amount,
    coalesce(sum(amount) filter (where payment_method = 'gift_card'), 0)     as gift_card_amount,
    coalesce(sum(amount) filter (where payment_method = 'bank_transfer'), 0) as bank_transfer_amount,
    sum(amount) as total_amount,
    count(*) as payment_count
from {{ source('stripe', 'payments') }}
where order_id is not null
group by order_id
