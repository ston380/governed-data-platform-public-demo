-- One row per product price version (the catalogue is re-priced quarterly).
{{ config(unique_key=['product_id', 'price_version']) }}

with src as (
    select * from {{ source('bronze', 'products') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (
            partition by product_id, price_version order by updated_at desc, _dlt_load_id desc
        ) as rn
    from src
)

select
    product_id,
    product_name,
    category,
    cast(price_version as integer) as price_version,
    cast(list_price_eur as decimal(12, 2)) as list_price_eur,
    cast(unit_cost_eur as decimal(12, 2)) as unit_cost_eur,
    cast(is_active as boolean) as is_active,
    {{ to_ts('updated_at') }} as valid_from,
    _dlt_load_id
from ranked
where rn = 1
