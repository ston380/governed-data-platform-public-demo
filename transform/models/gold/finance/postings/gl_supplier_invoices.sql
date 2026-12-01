-- Operating-cost invoices from the ERP (rent, utilities, maintenance, marketing, head-office
-- services), each paid in full on its due date.
with ctx as (
    select * from {{ ref('gl_context') }}
),

invoices as (
    select i.*
    from {{ ref('slv_ap_invoices') }} as i
    cross join ctx
    where i.invoice_date <= ctx.as_of_date
),

invoice_lines as (
    select
        i.invoice_id as journal_id,
        'supplier_invoice' as journal_type,
        i.entity_id,
        i.store_id,
        i.invoice_date as posting_date,
        i.invoice_id as document_id,
        l.account_code,
        l.amount_local,
        cast(null as varchar) as cash_flow_line
    from invoices as i
    cross join unnest(
        array[i.account_code, '1560', '2400'],
        array[i.net_amount, i.vat_amount, cast(-i.gross_amount as decimal(18, 2))]
    ) as l (account_code, amount_local)
),

payment_lines as (
    select
        concat('PAY-', i.invoice_id) as journal_id,
        'supplier_payment' as journal_type,
        i.entity_id,
        i.store_id,
        i.due_date as posting_date,
        i.invoice_id as document_id,
        l.account_code,
        l.amount_local,
        l.cash_flow_line
    from invoices as i
    cross join ctx
    cross join
        unnest(
            array['2400', '1900'],
            array[i.gross_amount, cast(-i.gross_amount as decimal(18, 2))],
            array[null, 'CD20']
        ) as l (account_code, amount_local, cash_flow_line)
    where i.due_date <= ctx.as_of_date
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
from (
    select * from invoice_lines
    union all
    select * from payment_lines
) as all_lines
