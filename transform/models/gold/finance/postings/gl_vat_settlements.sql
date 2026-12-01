-- Monthly VAT return: output VAT less input VAT for the month is paid (or refunded) on the 12th
-- of the following month.
with ctx as (
    select * from {{ ref('gl_context') }}
),

vat_lines as (
    select
        entity_id,
        posting_date,
        account_code,
        amount_local
    from {{ ref('gl_sales') }}
    where account_code in ('1560', '2500')
    union all
    select
        entity_id,
        posting_date,
        account_code,
        amount_local
    from {{ ref('gl_inventory_purchases') }}
    where account_code in ('1560', '2500')
    union all
    select
        entity_id,
        posting_date,
        account_code,
        amount_local
    from {{ ref('gl_supplier_invoices') }}
    where account_code in ('1560', '2500')
),

returns as (
    select
        v.entity_id,
        date_trunc('month', v.posting_date) as vat_month,
        sum(if(v.account_code = '2500', v.amount_local, 0)) as output_vat,
        sum(if(v.account_code = '1560', v.amount_local, 0)) as input_vat
    from vat_lines as v
    group by 1, 2
),

due as (
    select
        r.*,
        date_add('day', 11, date_add('month', 1, r.vat_month)) as payment_date
    from returns as r
    cross join ctx
    where date_add('day', 11, date_add('month', 1, r.vat_month)) <= ctx.as_of_date
)

select
    concat('VAT-', d.entity_id, '-', date_format(d.vat_month, '%Y%m')) as journal_id,
    'vat_settlement' as journal_type,
    d.entity_id,
    cast(null as varchar) as store_id,
    d.payment_date as posting_date,
    concat('VAT-', d.entity_id, '-', date_format(d.vat_month, '%Y%m')) as document_id,
    l.account_code,
    l.amount_local,
    cast(null as double) as amount_eur_override,
    l.cash_flow_line
from due as d
cross join unnest(
    array['2500', '1560', '1900'],
    array[
        cast(-d.output_vat as decimal(18, 2)),
        cast(-d.input_vat as decimal(18, 2)),
        cast(d.output_vat + d.input_vat as decimal(18, 2))
    ],
    array[null, null, 'CD35']
) as l (account_code, amount_local, cash_flow_line)
