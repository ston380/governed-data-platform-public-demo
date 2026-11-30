{{ config(unique_key='store_id') }}

with src as (
    select * from {{ source('bronze', 'stores') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (partition by store_id order by updated_at desc, _dlt_load_id desc) as rn
    from src
)

select
    cast(store_id as varchar) as store_id,
    store_name,
    city,
    upper(country_code) as country_code,
    upper(currency_code) as currency_code,
    cast(latitude as double) as latitude,
    cast(longitude as double) as longitude,
    cast(opened_date as date) as opened_date,
    {{ to_ts('updated_at') }} as updated_at,
    _dlt_load_id
from ranked
where rn = 1
