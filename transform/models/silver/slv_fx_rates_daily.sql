-- Calendar-day FX rates: carries the last ECB business-day rate into weekends and holidays,
-- and adds EUR = 1.0. Rebuilt in full each run (small), because late rates can backfill gaps.
{{ config(materialized='table') }}

with rates as (
    select
        rate_date,
        quote_currency,
        rate
    from {{ ref('slv_fx_rates') }}
),

spine as (
    select t.d as rate_date
    from (select min(rate_date) as first_date from rates) as b
    cross join unnest(sequence(b.first_date, current_date, interval '1' day)) as t (d)
),

currencies as (
    select distinct quote_currency from rates
),

latest_available as (
    select
        s.rate_date,
        c.quote_currency,
        max(r.rate_date) as source_rate_date
    from spine as s
    cross join currencies as c
    inner join rates as r
        on c.quote_currency = r.quote_currency and s.rate_date >= r.rate_date
    group by 1, 2
)

select
    la.rate_date,
    la.quote_currency as currency_code,
    r.rate as eur_rate,
    la.source_rate_date
from latest_available as la
inner join rates as r
    on la.quote_currency = r.quote_currency and la.source_rate_date = r.rate_date

union all

select
    s.rate_date,
    'EUR' as currency_code,
    1.0 as eur_rate,
    s.rate_date as source_rate_date
from spine as s
