-- The direct and indirect cash flow statements give the same operating, investing and financing
-- totals, per entity and month, and the closing cash equals the balance sheet's cash.
with s as (
    select * from {{ ref('fct_financial_statements') }}
),

pairs as (
    select
        d.entity_id,
        d.month_end_date,
        d.line_code as direct_line,
        d.amount_eur as direct_eur,
        i.amount_eur as indirect_eur
    from s as d
    inner join s as i
        on
            d.entity_id = i.entity_id
            and d.month_end_date = i.month_end_date
            and i.line_code = replace(d.line_code, 'CD', 'CI')
    where d.line_code in ('CD59', 'CD69', 'CD79', 'CD80', 'CD95')

    union all

    select
        c.entity_id,
        c.month_end_date,
        'CD95 vs BS40' as direct_line,
        c.amount_eur as direct_eur,
        b.amount_eur as indirect_eur
    from s as c
    inner join s as b
        on c.entity_id = b.entity_id and c.month_end_date = b.month_end_date and b.line_code = 'BS40'
    where c.line_code = 'CD95'
)

select *
from pairs
where abs(direct_eur - indirect_eur) > 0.05
