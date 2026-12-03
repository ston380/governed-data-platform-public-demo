-- Grain: entity x month x statement line. The monthly financial statements of each legal entity
-- in its own currency (amount_local) and translated to EUR (amount_eur), plus an ELIM entity
-- with the consolidation eliminations. The group figure for any line is the sum over all
-- entities including ELIM, so a Power BI matrix with entities as columns is the consolidation
-- worksheet.
--
-- Statements (statement_lines seed for the layout):
--   PL   income statement for the month
--   BS   balance sheet at the month end (at the latest day with data for the current month)
--   CFD  cash flow statement, direct method
--   CFI  cash flow statement, indirect method (from profit before tax)
-- Signs are as presented: income, assets, equity, liabilities and cash inflows positive.
--
-- Eliminations: the parent's investments against the subsidiaries' share capital (both at the
-- historical EUR amount), and the intercompany management fees (income, expense and cash flows).
-- The translation reserve (BS66) is each subsidiary's translation difference: translated net
-- assets less equity at historical rates and profit at transaction rates.
with ctx as (
    select * from {{ ref('gl_context') }}
),

accounts as (
    select * from {{ ref('chart_of_accounts') }}
),

layout as (
    select * from {{ ref('statement_lines') }}
),

entities as (
    select
        entity_id,
        currency_code,
        is_parent
    from {{ ref('slv_legal_entities') }}
),

periods as (
    select distinct
        d.month_end_date,
        greatest(d.month_start_date, date_add('day', 1, ctx.opening_date)) as period_start_date,
        least(d.month_end_date, ctx.as_of_date) as period_end_date,
        d.month_end_date <= ctx.as_of_date as is_closed_month
    from {{ ref('dim_date') }} as d
    cross join ctx
    where d.month_end_date >= ctx.opening_date and d.month_start_date <= ctx.as_of_date
),

entity_periods as (
    select
        e.entity_id,
        e.currency_code,
        e.is_parent,
        p.*,
        p.period_start_date <= p.period_end_date as has_flows,
        opening_fx.eur_rate as opening_rate
    from entities as e
    cross join periods as p
    left join {{ ref('slv_fx_rates_daily') }} as opening_fx
        on
            e.currency_code = opening_fx.currency_code
            and date_add('day', -1, p.period_start_date) = opening_fx.rate_date
),

lines as (
    select
        l.*,
        a.statement,
        a.statement_line,
        a.indirect_cash_flow_line
    from {{ ref('fct_gl_journal_lines') }} as l
    inner join accounts as a on l.account_code = a.account_code
),

period_lines as (
    -- the lines that fall in each period (never the opening balance journal)
    select
        ep.month_end_date,
        l.*
    from lines as l
    inner join entity_periods as ep
        on
            l.entity_id = ep.entity_id
            and l.posting_date between ep.period_start_date and ep.period_end_date
    where ep.has_flows and l.journal_type != 'opening_balance'
),

-- ------------------------------------------------------------------ income statement
income_statement as (
    select
        entity_id,
        month_end_date,
        'PL' as statement,
        statement_line as line_code,
        -sum(amount_local) as amount_local,
        -sum(amount_eur) as amount_eur
    from period_lines
    where statement = 'PL'
    group by 1, 2, 3, 4
),

-- ------------------------------------------------------------------ balance sheet
tb as (
    select
        t.*,
        a.statement,
        a.statement_line,
        a.account_type
    from {{ ref('fct_trial_balance') }} as t
    inner join accounts as a on t.account_code = a.account_code
),

bs_translated as (
    -- assets and liabilities at the closing rate; share capital at the historical amount
    select
        entity_id,
        month_end_date,
        statement_line as line_code,
        if(account_type = 'asset', 1, -1) * closing_local as amount_local,
        if(account_type = 'asset', 1, -1)
        * if(account_type = 'equity', cumulative_eur, closing_eur_at_closing_rate) as amount_eur
    from tb
    where statement = 'BS' and account_code != '2090'
),

bs_earnings as (
    -- retained earnings = opening retained earnings + profit of earlier years; profit for the
    -- year = this calendar year's profit to date. Both at transaction rates.
    select
        entity_id,
        month_end_date,
        -sum(if(account_code = '2090', closing_local, closing_local - ytd_local)) as retained_local,
        -sum(if(account_code = '2090', cumulative_eur, cumulative_eur - ytd_eur)) as retained_eur,
        -sum(if(statement = 'PL', ytd_local, 0)) as profit_local,
        -sum(if(statement = 'PL', ytd_eur, 0)) as profit_eur
    from tb
    where statement = 'PL' or account_code = '2090'
    group by 1, 2
),

bs_lines as (
    select
        entity_id,
        month_end_date,
        line_code,
        sum(amount_local) as amount_local,
        sum(amount_eur) as amount_eur
    from bs_translated
    group by 1, 2, 3

    union all

    select
        entity_id,
        month_end_date,
        'BS62' as line_code,
        retained_local,
        retained_eur
    from bs_earnings

    union all

    select
        entity_id,
        month_end_date,
        'BS64' as line_code,
        profit_local,
        profit_eur
    from bs_earnings
),

translation_reserve as (
    -- whatever makes the translated balance sheet balance: assets - liabilities - other equity
    select
        b.entity_id,
        b.month_end_date,
        'BS66' as line_code,
        0 as amount_local,
        sum(if(ly.sort_order < 50, b.amount_eur, -b.amount_eur)) as amount_eur
    from bs_lines as b
    inner join layout as ly on b.line_code = ly.line_code
    group by 1, 2
),

balance_sheet as (
    select
        entity_id,
        month_end_date,
        'BS' as statement,
        line_code,
        amount_local,
        amount_eur
    from (
        select * from bs_lines
        union all
        select * from translation_reserve
    ) as all_lines
),

-- ------------------------------------------------------------------ cash flow statements
cash_positions as (
    -- cash at the start of the period (translated at the rate of the day before) and at the end
    select
        ep.entity_id,
        ep.month_end_date,
        sum(if(l.posting_date < ep.period_start_date, l.amount_local, 0)) as opening_local,
        sum(if(l.posting_date < ep.period_start_date, cast(l.amount_local as double), 0)) / max(ep.opening_rate)
            as opening_eur,
        sum(if(l.posting_date <= ep.period_end_date, l.amount_local, 0)) as closing_local
    from entity_periods as ep
    inner join lines as l on ep.entity_id = l.entity_id and l.account_code = '1900'
    where ep.has_flows
    group by 1, 2
),

closing_cash as (
    select
        entity_id,
        month_end_date,
        closing_eur_at_closing_rate as closing_eur
    from tb
    where account_code = '1900'
),

cash_flows_direct as (
    select
        entity_id,
        month_end_date,
        cash_flow_line as line_code,
        sum(amount_local) as amount_local,
        sum(amount_eur) as amount_eur
    from period_lines
    where account_code = '1900'
    group by 1, 2, 3
),

cash_flows_indirect as (
    select
        entity_id,
        month_end_date,
        indirect_cash_flow_line as line_code,
        -sum(amount_local) as amount_local,
        -sum(amount_eur) as amount_eur
    from period_lines
    where account_code != '1900'
    group by 1, 2, 3
),

direct_flow_totals as (
    select
        entity_id,
        month_end_date,
        sum(amount_eur) as flows_eur
    from cash_flows_direct
    group by 1, 2
),

cash_bridge as (
    -- opening cash, and the exchange difference: closing cash at the closing rate less opening
    -- cash at the opening rate less the period's flows at transaction rates
    select
        cp.entity_id,
        cp.month_end_date,
        cp.opening_local,
        cp.opening_eur,
        cc.closing_eur - cp.opening_eur - coalesce(f.flows_eur, 0) as fx_effect_eur
    from cash_positions as cp
    inner join closing_cash as cc on cp.entity_id = cc.entity_id and cp.month_end_date = cc.month_end_date
    left join direct_flow_totals as f on cp.entity_id = f.entity_id and cp.month_end_date = f.month_end_date
),

cash_flows as (
    select
        entity_id,
        month_end_date,
        'CFD' as statement,
        line_code,
        amount_local,
        amount_eur
    from cash_flows_direct
    union all
    select
        entity_id,
        month_end_date,
        'CFI' as statement,
        line_code,
        amount_local,
        amount_eur
    from cash_flows_indirect
    union all
    select
        cb.entity_id,
        cb.month_end_date,
        s.statement,
        concat(s.prefix, '85') as line_code,
        cb.opening_local as amount_local,
        cb.opening_eur as amount_eur
    from cash_bridge as cb
    cross join (values ('CFD', 'CD'), ('CFI', 'CI')) as s (statement, prefix)
    union all
    select
        cb.entity_id,
        cb.month_end_date,
        s.statement,
        concat(s.prefix, '90') as line_code,
        0 as amount_local,
        cb.fx_effect_eur as amount_eur
    from cash_bridge as cb
    cross join (values ('CFD', 'CD'), ('CFI', 'CI')) as s (statement, prefix)
),

-- ------------------------------------------------------------------ eliminations
entity_details as (
    select * from income_statement
    union all
    select * from balance_sheet
    union all
    select * from cash_flows
),

eliminations as (
    -- intercompany fees (PL12, PL55, CD40) and investments in subsidiaries (BS15) are removed in
    -- full; share capital (BS60) only for the subsidiaries, whose capital the parent's
    -- investments paid for
    select
        'ELIM' as entity_id,
        d.month_end_date,
        d.statement,
        d.line_code,
        cast(null as decimal(18, 2)) as amount_local,
        -sum(d.amount_eur) as amount_eur
    from entity_details as d
    inner join entities as e on d.entity_id = e.entity_id
    where
        d.line_code in ('PL12', 'PL55', 'CD40', 'BS15')
        or (d.line_code = 'BS60' and not e.is_parent)
    group by 2, 3, 4
),

details as (
    select * from entity_details
    union all
    select * from eliminations
),

-- ------------------------------------------------------------------ layout and subtotals
grid as (
    -- every line for every entity and period, so matrices show zeros rather than gaps
    select
        ep.entity_id,
        ep.currency_code,
        ep.month_end_date,
        ep.period_start_date,
        ep.period_end_date,
        ep.is_closed_month,
        ly.*
    from (
        select * from entity_periods
        union all
        select distinct
            'ELIM' as entity_id,
            'EUR' as currency_code,
            false as is_parent,
            month_end_date,
            period_start_date,
            period_end_date,
            is_closed_month,
            has_flows,
            1.0 as opening_rate
        from entity_periods
    ) as ep
    cross join layout as ly
    where (ly.statement = 'BS' or ep.has_flows) and ly.line_type != 'heading'
),

detail_totals as (
    select
        entity_id,
        month_end_date,
        line_code,
        sum(amount_local) as amount_local,
        sum(amount_eur) as amount_eur
    from details
    group by 1, 2, 3
),

detail_values as (
    select
        g.*,
        d.amount_local,
        d.amount_eur
    from grid as g
    left join detail_totals as d
        on g.entity_id = d.entity_id and g.month_end_date = d.month_end_date and g.line_code = d.line_code
),

rolled_up as (
    select
        g.entity_id,
        g.month_end_date,
        g.line_code,
        sum(v.amount_local) as amount_local,
        sum(v.amount_eur) as amount_eur
    from grid as g
    inner join detail_values as v
        on
            g.entity_id = v.entity_id
            and g.month_end_date = v.month_end_date
            and g.statement = v.statement
            and v.sort_order between g.rollup_from and g.rollup_to
            and v.line_type in ('detail', 'opening')
    where g.line_type in ('subtotal', 'total', 'closing')
    group by 1, 2, 3
)

select
    cast(date_format(v.month_end_date, '%Y%m%d') as integer) as date_key,
    v.entity_id,
    v.month_end_date,
    v.period_start_date,
    v.period_end_date,
    v.is_closed_month,
    v.statement,
    v.line_code,
    v.line_name,
    v.sort_order,
    v.line_type,
    v.currency_code,
    cast(
        coalesce(r.amount_local, v.amount_local, if(v.entity_id = 'ELIM', null, 0)) as decimal(18, 2)
    ) as amount_local,
    round(coalesce(r.amount_eur, v.amount_eur, 0), 2) as amount_eur
from detail_values as v
left join rolled_up as r
    on v.entity_id = r.entity_id and v.month_end_date = r.month_end_date and v.line_code = r.line_code
