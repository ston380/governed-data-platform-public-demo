-- Type 1 product dimension: current attributes and price. Historical cost is in fct_sales.
with ranked as (
    select
        *,
        row_number() over (partition by product_id order by price_version desc) as rn
    from {{ ref('slv_product_versions') }}
)

select
    product_id as product_key,
    product_id,
    product_name,
    category,
    case
        when category in ('Coffee', 'Tea') then 'Beverages'
        when category = 'Retail' then 'Retail'
        else 'Food'
    end as product_group,
    list_price_eur as current_list_price_eur,
    unit_cost_eur as current_unit_cost_eur,
    price_version as current_price_version,
    is_active
from ranked
where rn = 1
