-- ECB business-day rates, base EUR: 1 EUR = rate * quote_currency.
{{ config(unique_key=['rate_date', 'quote_currency']) }}

with src as (
    select * from {{ source('bronze', 'fx_rates') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (
            partition by rate_date, quote_currency order by fetched_at desc, _dlt_load_id desc
        ) as rn
    from src
)

select
    cast(rate_date as date) as rate_date,
    upper(base_currency) as base_currency,
    upper(quote_currency) as quote_currency,
    cast(rate as double) as rate,
    _dlt_load_id
from ranked
where rn = 1
