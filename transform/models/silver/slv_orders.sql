{{ config(unique_key='order_id', partitioned_by=['month(order_date)']) }}

with src as (
    select * from {{ source('bronze', 'orders') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (partition by order_id order by updated_at desc, _dlt_load_id desc) as rn
    from src
)

select
    order_id,
    store_id,
    customer_id,
    {{ to_ts('ordered_at') }} as ordered_at,
    cast(order_date as date) as order_date,
    channel,
    payment_method,
    lower(order_status) as order_status,
    cast(discount_pct as integer) as discount_pct,
    cast(order_total as decimal(14, 2)) as order_total,
    upper(currency_code) as currency_code,
    {{ to_ts('updated_at') }} as updated_at,
    _dlt_load_id
from ranked
where rn = 1
