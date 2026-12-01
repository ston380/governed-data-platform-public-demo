-- Total assets equal total equity and liabilities, for every entity and for the group, in the
-- entity's currency and in EUR. (In EUR the translation reserve closes the gap; a statement line
-- missing from the mapping would still show up here in the entity's currency.)
with totals as (
    select
        entity_id,
        month_end_date,
        sum(if(line_code = 'BS50', amount_local, 0)) as assets_local,
        sum(if(line_code = 'BS99', amount_local, 0)) as equity_liabilities_local,
        sum(if(line_code = 'BS50', amount_eur, 0)) as assets_eur,
        sum(if(line_code = 'BS99', amount_eur, 0)) as equity_liabilities_eur
    from {{ ref('fct_financial_statements') }}
    where statement = 'BS'
    group by 1, 2
),

checks as (
    select * from totals
    union all
    select
        'GROUP' as entity_id,
        month_end_date,
        null as assets_local,
        null as equity_liabilities_local,
        sum(assets_eur) as assets_eur,
        sum(equity_liabilities_eur) as equity_liabilities_eur
    from totals
    group by 2
)

select *
from checks
where
    abs(coalesce(assets_local, 0) - coalesce(equity_liabilities_local, 0)) > 0.01
    or abs(assets_eur - equity_liabilities_eur) > 0.05
