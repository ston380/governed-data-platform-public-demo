-- Management fees: the parent invoices each subsidiary in EUR, settled the same day. The
-- subsidiary books the fee in its own currency at that day's ECB rate. Both sides carry the
-- invoiced EUR amount (amount_eur_override), so they eliminate exactly on consolidation.
with ctx as (
    select * from {{ ref('gl_context') }}
),

charges as (
    select
        c.*,
        e.currency_code as subsidiary_currency,
        cast(round(c.amount_eur * fx.eur_rate, 2) as decimal(18, 2)) as amount_subsidiary
    from {{ ref('slv_intercompany_charges') }} as c
    cross join ctx
    inner join {{ ref('slv_legal_entities') }} as e on c.to_entity_id = e.entity_id
    inner join {{ ref('slv_fx_rates_daily') }} as fx
        on e.currency_code = fx.currency_code and c.charge_date = fx.rate_date
    where c.charge_date <= ctx.as_of_date
),

subsidiary as (
    select
        concat(c.charge_id, '-', c.to_entity_id) as journal_id,
        c.to_entity_id as entity_id,
        c.charge_id,
        c.charge_date,
        l.account_code,
        l.amount_local,
        l.amount_eur_override,
        l.cash_flow_line
    from charges as c
    cross join unnest(
        array['6900', '1900'],
        array[c.amount_subsidiary, cast(-c.amount_subsidiary as decimal(18, 2))],
        array[cast(c.amount_eur as double), -cast(c.amount_eur as double)],
        array[null, 'CD40']
    ) as l (account_code, amount_local, amount_eur_override, cash_flow_line)
),

parent as (
    select
        concat(c.charge_id, '-', c.from_entity_id) as journal_id,
        c.from_entity_id as entity_id,
        c.charge_id,
        c.charge_date,
        l.account_code,
        l.amount_local,
        l.amount_eur_override,
        l.cash_flow_line
    from charges as c
    cross join unnest(
        array['1900', '3900'],
        array[c.amount_eur, cast(-c.amount_eur as decimal(18, 2))],
        array[cast(c.amount_eur as double), -cast(c.amount_eur as double)],
        array['CD40', null]
    ) as l (account_code, amount_local, amount_eur_override, cash_flow_line)
)

select
    journal_id,
    'intercompany_fee' as journal_type,
    entity_id,
    cast(null as varchar) as store_id,
    charge_date as posting_date,
    charge_id as document_id,
    account_code,
    amount_local,
    amount_eur_override,
    cash_flow_line
from (
    select * from subsidiary
    union all
    select * from parent
) as all_lines
