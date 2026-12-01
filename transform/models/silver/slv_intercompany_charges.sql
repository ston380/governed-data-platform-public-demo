-- Intercompany management fees, invoiced in EUR by the parent and settled the same day.
{{ config(unique_key='charge_id') }}

with src as (
    select * from {{ source('bronze', 'erp_intercompany_charges') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (partition by charge_id order by _dlt_load_id desc) as rn
    from src
)

select
    charge_id,
    from_entity_id,
    to_entity_id,
    cast(charge_date as date) as charge_date,
    charge_type,
    cast(amount_eur as decimal(18, 2)) as amount_eur,
    _dlt_load_id
from ranked
where rn = 1
