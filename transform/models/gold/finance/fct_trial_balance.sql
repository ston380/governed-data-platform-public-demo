-- Grain: entity x account x month end. Movements and closing balances in the entity's currency,
-- the closing rate, and the closing balance translated at it. Months run from the opening
-- balance sheet to the latest day with data; the current month is "as at" that day.
with ctx as (
    select * from {{ ref('gl_context') }}
),

lines as (
    select * from {{ ref('fct_gl_journal_lines') }}
),

months as (
    select distinct
        d.month_end_date,
        least(d.month_end_date, ctx.as_of_date) as period_end_date
    from {{ ref('dim_date') }} as d
    cross join ctx
    where d.month_end_date >= ctx.opening_date and d.month_start_date <= ctx.as_of_date
),

pairs as (
    select distinct
        entity_id,
        account_code,
        currency_code
    from lines
),

movements as (
    select
        entity_id,
        account_code,
        last_day_of_month(posting_date) as month_end_date,
        sum(amount_local) as movement_local,
        sum(amount_eur) as movement_eur
    from lines
    group by 1, 2, 3
),

grid as (
    select
        p.entity_id,
        p.account_code,
        p.currency_code,
        m.month_end_date,
        m.period_end_date,
        coalesce(mv.movement_local, 0) as movement_local,
        coalesce(mv.movement_eur, 0) as movement_eur
    from pairs as p
    cross join months as m
    left join movements as mv
        on
            p.entity_id = mv.entity_id
            and p.account_code = mv.account_code
            and m.month_end_date = mv.month_end_date
),

cumulative as (
    select
        *,
        sum(movement_local) over (partition by entity_id, account_code order by month_end_date) as closing_local,
        sum(movement_eur) over (partition by entity_id, account_code order by month_end_date) as cumulative_eur,
        sum(movement_local) over (
            partition by entity_id, account_code, year(month_end_date) order by month_end_date
        ) as ytd_local,
        sum(movement_eur) over (
            partition by entity_id, account_code, year(month_end_date) order by month_end_date
        ) as ytd_eur
    from grid
)

select
    cast(date_format(c.month_end_date, '%Y%m%d') as integer) as date_key,
    c.entity_id,
    c.account_code,
    c.month_end_date,
    c.period_end_date,
    c.currency_code,
    cast(c.movement_local as decimal(18, 2)) as movement_local,
    cast(c.closing_local as decimal(18, 2)) as closing_local,
    cast(c.ytd_local as decimal(18, 2)) as ytd_local,
    c.movement_eur,
    c.cumulative_eur,
    c.ytd_eur,
    fx.eur_rate as closing_rate,
    cast(c.closing_local as double) / fx.eur_rate as closing_eur_at_closing_rate
from cumulative as c
left join {{ ref('slv_fx_rates_daily') }} as fx
    on c.currency_code = fx.currency_code and c.period_end_date = fx.rate_date
