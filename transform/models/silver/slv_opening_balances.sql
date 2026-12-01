-- Opening balance sheet lines from the ERP, signed (debit positive), in the entity's currency.
{{ config(unique_key='opening_balance_id') }}

with src as (
    select * from {{ source('bronze', 'erp_opening_balances') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (partition by opening_balance_id order by _dlt_load_id desc) as rn
    from src
)

select
    opening_balance_id,
    entity_id,
    cast(balance_date as date) as balance_date,
    cast(account_code as varchar) as account_code,
    cast(amount as decimal(18, 2)) as amount,
    upper(currency_code) as currency_code,
    cast(amount_eur_historical as double) as amount_eur_historical,
    _dlt_load_id
from ranked
where rn = 1
