-- Daily sales per store and payment method, from fct_sales (completed orders only, as in the
-- sales report). Prices in the sales data are net of VAT; the customer pays VAT on top. Cash
-- goes straight to the bank; card and mobile payments become a receivable until settlement.
-- Cost of goods sold uses the product cost at the order date, converted at that day's ECB rate.
with ctx as (
    select * from {{ ref('gl_context') }}
),

daily as (
    select
        f.store_key as store_id,
        f.order_date,
        f.payment_method,
        sum(f.line_amount_local) as revenue,
        round(sum(f.cost_eur * f.eur_rate), 2) as cogs
    from {{ ref('fct_sales') }} as f
    cross join ctx
    where f.is_completed and f.order_date <= ctx.as_of_date
    group by 1, 2, 3
),

priced as (
    select
        d.*,
        se.entity_id,
        cast(round(d.revenue * se.vat_rate, 2) as decimal(18, 2)) as vat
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
        l.cash_flow_line
    from priced as p
    cross join unnest(
        array[if(p.payment_method = 'cash', '1900', '1500'), '3000', '2500'],
        array[
            cast(p.revenue + p.vat as decimal(18, 2)),
            cast(-p.revenue as decimal(18, 2)),
            cast(-p.vat as decimal(18, 2))
        ],
        array[if(p.payment_method = 'cash', 'CD10'), null, null]
    ) as l (account_code, amount_local, cash_flow_line)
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
        cast(null as varchar) as cash_flow_line
    from (
        select
            store_id,
            entity_id,
            order_date,
            cast(sum(cogs) as decimal(18, 2)) as cogs
        from priced
        group by 1, 2, 3
    ) as p
    cross join unnest(
        array['4000', '1400'],
        array[p.cogs, -p.cogs]
    ) as l (account_code, amount_local)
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
    cast(null as double) as amount_eur_override,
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
    cast(null as double) as amount_eur_override,
    cash_flow_line
from cogs
