-- Capital purchases (paid in cash on delivery) and monthly straight-line depreciation.
-- Assets bought before the opening date are already in the opening balance sheet.
with ctx as (
    select * from {{ ref('gl_context') }}
),

assets as (
    select
        *,
        round(cost / useful_life_months, 2) as monthly_charge
    from {{ ref('slv_fixed_assets') }}
),

capex as (
    select
        concat('CPX-', a.asset_id) as journal_id,
        'capital_purchase' as journal_type,
        a.entity_id,
        a.store_id,
        a.acquired_date as posting_date,
        a.asset_id as document_id,
        l.account_code,
        l.amount_local,
        l.cash_flow_line
    from assets as a
    cross join ctx
    cross join
        unnest(
            array['1100', '1900'],
            array[a.cost, cast(-a.cost as decimal(18, 2))],
            array[null, 'CD60']
        ) as l (account_code, amount_local, cash_flow_line)
    where a.acquired_date > ctx.opening_date and a.acquired_date <= ctx.as_of_date
),

month_ends as (
    select distinct d.month_end_date
    from {{ ref('dim_date') }} as d
    cross join ctx
    where d.month_end_date > ctx.opening_date and d.month_end_date <= ctx.as_of_date
),

charges as (
    select
        a.entity_id,
        a.store_id,
        m.month_end_date,
        sum(
            least({{ depreciation_months('a.acquired_date', 'm.month_end_date') }} * a.monthly_charge, a.cost)
            - least(
                greatest({{ depreciation_months('a.acquired_date', 'm.month_end_date') }} - 1, 0)
                * a.monthly_charge,
                a.cost
            )
        ) as depreciation
    from assets as a
    inner join month_ends as m on a.acquired_date <= m.month_end_date
    group by 1, 2, 3
),

depreciation as (
    select
        concat('DEP-', c.entity_id, '-', coalesce(c.store_id, 'HQ'), '-', date_format(c.month_end_date, '%Y%m'))
            as journal_id,
        'depreciation' as journal_type,
        c.entity_id,
        c.store_id,
        c.month_end_date as posting_date,
        l.account_code,
        l.amount_local,
        cast(null as varchar) as cash_flow_line
    from charges as c
    cross join
        unnest(
            array['7000', '1190'],
            array[cast(c.depreciation as decimal(18, 2)), cast(-c.depreciation as decimal(18, 2))]
        ) as l (account_code, amount_local)
    where c.depreciation != 0
)

select
    journal_id,
    journal_type,
    entity_id,
    store_id,
    posting_date,
    document_id,
    account_code,
    amount_local,
    cast(null as double) as amount_eur_override,
    cash_flow_line
from capex

union all

select
    journal_id,
    journal_type,
    entity_id,
    store_id,
    posting_date,
    journal_id as document_id,
    account_code,
    amount_local,
    cast(null as double) as amount_eur_override,
    cash_flow_line
from depreciation
