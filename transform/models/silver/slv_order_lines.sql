{{ config(unique_key='order_line_id') }}

with src as (
    select * from {{ source('bronze', 'order_lines') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (
            partition by order_line_id order by updated_at desc, _dlt_load_id desc
        ) as rn
    from src
)

select
    order_line_id,
    order_id,
    cast(line_number as integer) as line_number,
    product_id,
    cast(quantity as integer) as quantity,
    cast(unit_price as decimal(12, 2)) as unit_price,
    cast(discount_amount as decimal(12, 2)) as discount_amount,
    cast(line_amount as decimal(14, 2)) as line_amount,
    upper(currency_code) as currency_code,
    {{ to_ts('updated_at') }} as updated_at,
    _dlt_load_id
from ranked
where rn = 1
