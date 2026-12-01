-- Card and mobile payments reach the bank two days after the sale, less a 1.4% acquirer fee.
with ctx as (
    select * from {{ ref('gl_context') }}
),

receivables as (
    select
        entity_id,
        store_id,
        posting_date as sale_date,
        journal_id as sale_journal_id,
        amount_local as gross
    from {{ ref('gl_sales') }}
    where account_code = '1500'
),

settled as (
    select
        r.*,
        date_add('day', 2, r.sale_date) as settlement_date,
        cast(round(r.gross * 0.014, 2) as decimal(18, 2)) as fee
    from receivables as r
    cross join ctx
    where date_add('day', 2, r.sale_date) <= ctx.as_of_date
)

select
    replace(s.sale_journal_id, 'SAL-', 'STL-') as journal_id,
    'card_settlement' as journal_type,
    s.entity_id,
    s.store_id,
    s.settlement_date as posting_date,
    s.sale_journal_id as document_id,
    l.account_code,
    l.amount_local,
    cast(null as double) as amount_eur_override,
    l.cash_flow_line
from settled as s
cross join unnest(
    array['1900', '6400', '1500'],
    array[cast(s.gross - s.fee as decimal(18, 2)), s.fee, cast(-s.gross as decimal(18, 2))],
    array['CD10', null, null]
) as l (account_code, amount_local, cash_flow_line)
