-- Opening balance sheet, dated the day before the first day of data. The ERP gives cash, inventory,
-- loans, share capital and investments. Fixed assets come from the asset register (cost less the
-- depreciation charged up to the opening date), and retained earnings balance the journal.
with ctx as (
    select * from {{ ref('gl_context') }}
),

erp_lines as (
    select
        entity_id,
        account_code,
        amount as amount_local,
        amount_eur_historical as amount_eur_override
    from {{ ref('slv_opening_balances') }}
),

assets as (
    select
        fa.entity_id,
        fa.cost,
        {{ depreciation_months('fa.acquired_date', 'ctx.opening_date') }} as months_depreciated,
        round(fa.cost / fa.useful_life_months, 2) as monthly_charge
    from {{ ref('slv_fixed_assets') }} as fa
    cross join ctx
    where fa.acquired_date <= ctx.opening_date
),

asset_lines as (
    select
        entity_id,
        '1100' as account_code,
        sum(cost) as amount_local,
        cast(null as double) as amount_eur_override
    from assets
    group by 1

    union all

    select
        entity_id,
        '1190' as account_code,
        -sum(least(months_depreciated * monthly_charge, cost)) as amount_local,
        cast(null as double) as amount_eur_override
    from assets
    group by 1
),

lines as (
    select * from erp_lines
    union all
    select * from asset_lines
),

retained_earnings as (
    -- the EUR amount of this line is set in fct_gl_journal_lines, after translation
    select
        entity_id,
        '2090' as account_code,
        -sum(amount_local) as amount_local,
        cast(null as double) as amount_eur_override
    from lines
    group by 1
)

select
    concat('OPN-', l.entity_id) as journal_id,
    'opening_balance' as journal_type,
    l.entity_id,
    cast(null as varchar) as store_id,
    ctx.opening_date as posting_date,
    concat('OPN-', l.entity_id) as document_id,
    l.account_code,
    cast(l.amount_local as decimal(18, 2)) as amount_local,
    l.amount_eur_override,
    cast(null as varchar) as cash_flow_line
from (
    select * from lines
    union all
    select * from retained_earnings
) as l
cross join ctx
