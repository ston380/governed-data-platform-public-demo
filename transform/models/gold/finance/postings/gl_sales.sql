-- Daily sales per store and payment method, from fct_sales (completed orders only, as in the
-- sales report). Prices in the sales data are net of VAT; the customer pays VAT on top. Cash
-- goes straight to the bank; card and mobile payments become a receivable until settlement.
-- Cost of goods sold uses the product cost at the order date, converted at that day's ECB rate.
--
-- EUR amounts come from fct_sales (amount_eur_override): revenue is the sum of the order lines'
-- line_amount_eur and cost of goods the sum of cost_eur. Converting the daily local total again
-- would round differently from the order lines, so the statements' revenue and cost of goods
-- would differ by cents from the sales report for non-euro entities. VAT is converted at the
-- day's rate, and the receivable or cash line takes revenue + VAT so the journal balances in EUR.
with ctx as (
    select * from {{ ref('gl_context') }}
),

daily as (
    select
        f.store_key as store_id,
        f.order_date,
        f.payment_method,
        sum(f.line_amount_local) as revenue,
        round(sum(f.cost_eur * f.eur_rate), 2) as cogs,
        max(f.eur_rate) as eur_rate,
        cast(sum(f.line_amount_eur) as double) as revenue_eur,
        cast(sum(f.cost_eur) as double) as cogs_eur
    from {{ ref('fct_sales') }} as f
    cross join ctx
    where f.is_completed and f.order_date <= ctx.as_of_date
    group by 1, 2, 3
),

priced as (
    select
        d.*,
        se.entity_id,
        cast(round(d.revenue * se.vat_rate, 2) as decimal(18, 2)) as vat,
        cast(round(d.revenue * se.vat_rate, 2) as double) / d.eur_rate as vat_eur
    from daily as d
    inner join {{ ref('gl_store_entities') }} as se on d.store_id = se.store_id
),

sales as (
    select
        concat('SAL-', p.store_id, '-', date_format(p.order_date, '%Y%m%d'), '-', p.payment_method) as journal_id,
        'sales' as journal_type,
        p.entity_id,
        p.store_id,
        p.order_date as posting_date,
        l.account_code,
        l.amount_local,
        l.amount_eur_override,
        l.cash_flow_line
    from priced as p
    cross join unnest(
        array[if(p.payment_method = 'cash', '1900', '1500'), '3000', '2500'],
        array[
            cast(p.revenue + p.vat as decimal(18, 2)),
            cast(-p.revenue as decimal(18, 2)),
            cast(-p.vat as decimal(18, 2))
        ],
        array[p.revenue_eur + p.vat_eur, -p.revenue_eur, -p.vat_eur],
        array[if(p.payment_method = 'cash', 'CD10'), null, null]
    ) as l (account_code, amount_local, amount_eur_override, cash_flow_line)
),

cogs as (
    select
        concat('COG-', p.store_id, '-', date_format(p.order_date, '%Y%m%d')) as journal_id,
        'cost_of_sales' as journal_type,
        p.entity_id,
        p.store_id,
        p.order_date as posting_date,
        l.account_code,
        l.amount_local,
        l.amount_eur_override,
        cast(null as varchar) as cash_flow_line
    from (
        select
            store_id,
            entity_id,
            order_date,
            cast(sum(cogs) as decimal(18, 2)) as cogs,
            sum(cogs_eur) as cogs_eur
        from priced
        group by 1, 2, 3
    ) as p
    cross join unnest(
        array['4000', '1400'],
        array[p.cogs, -p.cogs],
        array[p.cogs_eur, -p.cogs_eur]
    ) as l (account_code, amount_local, amount_eur_override)
)

select
    journal_id,
    journal_type,
    entity_id,
    store_id,
    posting_date,
    journal_id as document_id,
    account_code,
    amount_local,
    amount_eur_override,
    cash_flow_line
from sales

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
    amount_eur_override,
    cash_flow_line
from cogs
