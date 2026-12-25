-- models/marts/order_payment_pivot.sql (before)
select
    order_id,
    sum(case when payment_method = 'credit_card' then amount else 0 end) as credit_card_amount,
    sum(case when payment_method = 'gift_card'   then amount else 0 end) as gift_card_amount,
    sum(case when payment_method = 'bank_transfer' then amount else 0 end) as bank_transfer_amount,
    sum(amount) as total_amount,
    count(*) as payment_count
from {{ source('stripe', 'payments') }}
group by order_id
having order_id is not null
