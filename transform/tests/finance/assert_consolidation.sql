-- Consolidation checks, per month in EUR:
--   * EUR entities have no translation reserve (nothing to translate);
--   * after eliminations, the group has no intercompany income, expense, cash flows or
--     investments in subsidiaries left, and share capital is the parent's only.
with s as (
    select
        f.*,
        e.currency_code as functional_currency,
        e.is_parent
    from {{ ref('fct_financial_statements') }} as f
    inner join {{ ref('dim_legal_entity') }} as e on f.entity_id = e.entity_id
),

eur_reserve as (
    select
        entity_id,
        month_end_date,
        'translation reserve of a EUR entity' as failure,
        amount_eur
    from s
    where line_code = 'BS66' and functional_currency = 'EUR' and abs(amount_eur) > 0.01
),

group_totals as (
    select
        month_end_date,
        line_code,
        sum(amount_eur) as group_eur,
        sum(if(is_parent, amount_eur, 0)) as parent_eur
    from s
    where line_code in ('PL12', 'PL55', 'CD40', 'BS15', 'BS60')
    group by 1, 2
)

select * from eur_reserve
union all
select
    'GROUP' as entity_id,
    month_end_date,
    concat(line_code, ' not eliminated') as failure,
    group_eur as amount_eur
from group_totals
where
    (line_code != 'BS60' and abs(group_eur) > 0.01)
    or (line_code = 'BS60' and abs(group_eur - parent_eur) > 0.01)
