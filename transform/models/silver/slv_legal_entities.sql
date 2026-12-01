-- Legal entities: the parent (WCG) and one subsidiary per country, with its functional currency.
{{ config(unique_key='entity_id') }}

with src as (
    select * from {{ source('bronze', 'erp_legal_entities') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (partition by entity_id order by _dlt_load_id desc) as rn
    from src
)

select
    entity_id,
    entity_name,
    upper(country_code) as country_code,
    upper(currency_code) as currency_code,
    parent_entity_id,
    cast(is_parent as boolean) as is_parent,
    cast(vat_rate as double) as vat_rate,
    cast(income_tax_rate as double) as income_tax_rate,
    _dlt_load_id
from ranked
where rn = 1
