-- The parent's bank loan: interest and repayments, both paid from the bank.
with ctx as (
    select * from {{ ref('gl_context') }}
)

select
    t.transaction_id as journal_id,
    concat('loan_', t.transaction_type) as journal_type,
    t.entity_id,
    cast(null as varchar) as store_id,
    t.transaction_date as posting_date,
    t.transaction_id as document_id,
    l.account_code,
    l.amount_local,
    cast(null as double) as amount_eur_override,
    l.cash_flow_line
from {{ ref('slv_financing_transactions') }} as t
cross join ctx
cross join
    unnest(
        array[if(t.transaction_type = 'interest', '8000', '2300'), '1900'],
        array[t.amount, cast(-t.amount as decimal(18, 2))],
        array[null, if(t.transaction_type = 'interest', 'CD50', 'CD70')]
    ) as l (account_code, amount_local, cash_flow_line)
where t.transaction_date <= ctx.as_of_date
