with spine as (
    select d as calendar_date
    from unnest(
        sequence(
            date '{{ var("dim_date_start") }}',
            date_add('year', {{ var("dim_date_years_ahead") }}, current_date),
            interval '1' day
        )
    ) as t (d)
)

select
    cast(date_format(calendar_date, '%Y%m%d') as integer) as date_key,
    calendar_date,
    year(calendar_date) as year,
    quarter(calendar_date) as quarter,
    concat('Q', cast(quarter(calendar_date) as varchar)) as quarter_name,
    month(calendar_date) as month,
    date_format(calendar_date, '%M') as month_name,
    date_format(calendar_date, '%b') as month_short,
    date_format(calendar_date, '%Y-%m') as year_month,
    week_of_year(calendar_date) as iso_week,
    day_of_month(calendar_date) as day_of_month,
    day_of_week(calendar_date) as day_of_week,
    date_format(calendar_date, '%W') as day_name,
    day_of_week(calendar_date) >= 6 as is_weekend,
    date_trunc('week', calendar_date) as week_start_date,
    date_add('day', 6, date_trunc('week', calendar_date)) as week_end_date,
    date_trunc('month', calendar_date) as month_start_date,
    date_add('day', -1, date_add('month', 1, date_trunc('month', calendar_date))) as month_end_date,
    calendar_date < current_date as is_past
from spine
