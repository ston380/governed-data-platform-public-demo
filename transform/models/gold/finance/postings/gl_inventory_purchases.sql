-- Stock is replenished weekly per subsidiary. Each Monday it tops stock up to two weeks of the
-- previous week's cost of sales, on a supplier invoice paid 30 days later. Input VAT is reclaimed
-- in the VAT return.
--
-- With target T(w) = 2 x C(w), where C(w) is the cost of sales of the week just ended, and stock
-- of T(w-1) - C(w) before the delivery, the order is T(w) - (T(w-1) - C(w)) = 3 C(w) - 2 C(w-1).
-- The first order uses the opening stock instead of T(w-1). Orders are never negative: stock
-- left above target after a slow week simply stays there.
with ctx as (
    select * from {{ ref('gl_context') }}
),

weekly as (
    select
        entity_id,
        date_trunc('week', posting_date) as week_start,
        sum(amount_local) as cost_of_sales
    from {{ ref('gl_sales') }}
    where account_code = '4000'
    group by 1, 2
),

opening_stock as (
    select
        entity_id,
        sum(amount) as amount
    from {{ ref('slv_opening_balances') }}
    where account_code = '1400'
    group by 1
),

orders as (
    select
        w.entity_id,
        date_add('day', 7, w.week_start) as invoice_date,
        case
            when lag(w.cost_of_sales) over (partition by w.entity_id order by w.week_start) is null
                then 2 * w.cost_of_sales - (coalesce(o.amount, 0) - w.cost_of_sales)
            else 3 * w.cost_of_sales - 2 * lag(w.cost_of_sales) over (partition by w.entity_id order by w.week_start)
        end as order_amount
    from weekly as w
    left join opening_stock as o on w.entity_id = o.entity_id
),

invoices as (
    select
        o.entity_id,
        o.invoice_date,
        date_add('day', 30, o.invoice_date) as due_date,
        concat('PUR-', o.entity_id, '-', date_format(o.invoice_date, '%Y%m%d')) as document_id,
        cast(greatest(o.order_amount, 0) as decimal(18, 2)) as net,
        cast(round(greatest(o.order_amount, 0) * e.vat_rate, 2) as decimal(18, 2)) as vat
    from orders as o
    inner join {{ ref('slv_legal_entities') }} as e on o.entity_id = e.entity_id
    cross join ctx
    where o.invoice_date <= ctx.as_of_date and o.order_amount > 0
),

invoice_lines as (
    select
        i.document_id as journal_id,
        'inventory_purchase' as journal_type,
        i.entity_id,
        cast(null as varchar) as store_id,
        i.invoice_date as posting_date,
        i.document_id,
        l.account_code,
        l.amount_local,
        cast(null as varchar) as cash_flow_line
    from invoices as i
    cross join unnest(
        array['1400', '1560', '2400'],
        array[i.net, i.vat, cast(-(i.net + i.vat) as decimal(18, 2))]
    ) as l (account_code, amount_local)
),

payment_lines as (
    select
        replace(i.document_id, 'PUR-', 'PAY-PUR-') as journal_id,
        'supplier_payment' as journal_type,
        i.entity_id,
        cast(null as varchar) as store_id,
        i.due_date as posting_date,
        i.document_id,
        l.account_code,
        l.amount_local,
        l.cash_flow_line
    from invoices as i
    cross join ctx
    cross join
        unnest(
            array['2400', '1900'],
            array[cast(i.net + i.vat as decimal(18, 2)), cast(-(i.net + i.vat) as decimal(18, 2))],
            array[null, 'CD20']
        ) as l (account_code, amount_local, cash_flow_line)
    where i.due_date <= ctx.as_of_date
)

select
    *,
    cast(null as double) as amount_eur_override
from invoice_lines

union all

select
    *,
    cast(null as double) as amount_eur_override
from payment_lines
