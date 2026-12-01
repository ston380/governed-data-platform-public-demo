-- Legal entities, plus the ELIM member that holds the consolidation eliminations.
select
    entity_id as entity_key,
    entity_id,
    entity_name,
    country_code,
    currency_code,
    parent_entity_id,
    is_parent,
    vat_rate,
    income_tax_rate,
    -- parent first, then the subsidiaries alphabetically, eliminations last
    row_number() over (order by is_parent desc, entity_id asc) as sort_order
from {{ ref('slv_legal_entities') }}

union all

select
    'ELIM' as entity_key,
    'ELIM' as entity_id,
    'Consolidation eliminations' as entity_name,
    cast(null as varchar) as country_code,
    'EUR' as currency_code,
    'WCG' as parent_entity_id,
    false as is_parent,
    cast(null as double) as vat_rate,
    cast(null as double) as income_tax_rate,
    99 as sort_order
