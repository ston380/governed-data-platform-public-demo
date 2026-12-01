-- Each store belongs to the subsidiary of its country (WC + country code).
select
    s.store_id,
    e.entity_id,
    e.currency_code,
    e.vat_rate
from {{ ref('slv_stores') }} as s
inner join {{ ref('slv_legal_entities') }} as e on concat('WC', s.country_code) = e.entity_id
