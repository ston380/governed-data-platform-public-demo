-- Bank loan interest and repayments, paid from the entity's bank account on the transaction date.
{{ config(unique_key='transaction_id') }}

with src as (
    select * from {{ source('bronze', 'erp_financing_transactions') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (partition by transaction_id order by _dlt_load_id desc) as rn
    from src
)

select
    transaction_id,
    entity_id,
    cast(transaction_date as date) as transaction_date,
    lower(transaction_type) as transaction_type,
    counterparty,
    cast(amount as decimal(18, 2)) as amount,
    upper(currency_code) as currency_code,
    _dlt_load_id
from ranked
where rn = 1
