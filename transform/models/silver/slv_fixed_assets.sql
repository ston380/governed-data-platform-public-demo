-- Fixed-asset register: one row per asset, cost in the entity's currency, straight-line life.
{{ config(unique_key='asset_id') }}

with src as (
    select * from {{ source('bronze', 'erp_fixed_assets') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (partition by asset_id order by _dlt_load_id desc) as rn
    from src
)

select
    asset_id,
    entity_id,
    store_id,
    asset_class,
    cast(acquired_date as date) as acquired_date,
    cast(cost as decimal(18, 2)) as cost,
    cast(useful_life_months as integer) as useful_life_months,
    upper(currency_code) as currency_code,
    _dlt_load_id
from ranked
where rn = 1
