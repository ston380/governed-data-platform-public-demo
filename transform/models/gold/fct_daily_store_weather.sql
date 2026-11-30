-- Grain: store x day. Weather alongside that day's sales, for weather-impact analysis.
with weather as (
    select * from {{ ref('slv_weather_daily') }}
),

sales as (
    select
        store_key,
        order_date,
        count(distinct case when is_completed then order_id end) as completed_orders,
        sum(case when is_completed then quantity else 0 end) as units_sold,
        sum(net_revenue_eur) as net_revenue_eur
    from {{ ref('fct_sales') }}
    group by 1, 2
)

select
    cast(date_format(w.weather_date, '%Y%m%d') as integer) as date_key,
    w.store_id as store_key,
    w.weather_date,
    w.temp_min_c,
    w.temp_max_c,
    w.temp_mean_c,
    w.precipitation_mm,
    case
        when w.temp_mean_c < 0 then '1. Freezing (<0C)'
        when w.temp_mean_c < 10 then '2. Cold (0-10C)'
        when w.temp_mean_c < 20 then '3. Mild (10-20C)'
        else '4. Warm (20C+)'
    end as temperature_band,
    w.precipitation_mm >= 1.0 as is_rainy_day,
    coalesce(s.completed_orders, 0) as completed_orders,
    coalesce(s.units_sold, 0) as units_sold,
    coalesce(s.net_revenue_eur, 0) as net_revenue_eur
from weather as w
left join sales as s on w.store_id = s.store_key and w.weather_date = s.order_date
