{{ config(unique_key=['store_id', 'weather_date']) }}

with src as (
    select * from {{ source('bronze', 'weather_daily') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (
            partition by store_id, weather_date order by fetched_at desc, _dlt_load_id desc
        ) as rn
    from src
)

select
    store_id,
    city,
    cast(weather_date as date) as weather_date,
    cast(temperature_2m_max as double) as temp_max_c,
    cast(temperature_2m_min as double) as temp_min_c,
    cast(temperature_2m_mean as double) as temp_mean_c,
    cast(precipitation_sum as double) as precipitation_mm,
    _dlt_load_id
from ranked
where rn = 1
