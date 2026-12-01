-- Corporate income tax, accrued each month end on that month's profit before tax at the entity's
-- rate (a loss gives a credit; no deferred tax). The quarter's tax is paid on the 15th of the
-- month after the quarter ends.
with ctx as (
    select * from {{ ref('gl_context') }}
),

pl_accounts as (
    select account_code from {{ ref('chart_of_accounts') }}
    where statement = 'PL' and account_code != '8900'
),

monthly as (
    select
        p.entity_id,
        last_day_of_month(p.posting_date) as month_end_date,
        -sum(p.amount_local) as profit_before_tax
    from {{ ref('gl_pretax') }} as p
    inner join pl_accounts as a on p.account_code = a.account_code
    group by 1, 2
),

accruals as (
    select
        m.entity_id,
        m.month_end_date,
        -- the 15th of the month after the quarter
        date_add('day', 14, date_add('month', 3, date_trunc('quarter', m.month_end_date))) as payment_date,
        cast(round(m.profit_before_tax * e.income_tax_rate, 2) as decimal(18, 2)) as tax
    from monthly as m
    inner join {{ ref('slv_legal_entities') }} as e on m.entity_id = e.entity_id
    cross join ctx
    where m.month_end_date <= ctx.as_of_date
),

accrual_lines as (
    select
        concat('TAX-', a.entity_id, '-', date_format(a.month_end_date, '%Y%m')) as journal_id,
        'income_tax_accrual' as journal_type,
        a.entity_id,
        a.month_end_date as posting_date,
        l.account_code,
        l.amount_local,
        cast(null as varchar) as cash_flow_line
    from accruals as a
    cross join unnest(
        array['8900', '2600'],
        array[a.tax, cast(-a.tax as decimal(18, 2))]
    ) as l (account_code, amount_local)
),

payments as (
    select
        entity_id,
        payment_date,
        sum(tax) as tax
    from accruals
    group by 1, 2
),

payment_lines as (
    select
        concat('TXP-', p.entity_id, '-', date_format(p.payment_date, '%Y%m')) as journal_id,
        'income_tax_payment' as journal_type,
        p.entity_id,
        p.payment_date as posting_date,
        l.account_code,
        l.amount_local,
        l.cash_flow_line
    from payments as p
    cross join ctx
    cross join
        unnest(
            array['2600', '1900'],
            array[cast(p.tax as decimal(18, 2)), cast(-p.tax as decimal(18, 2))],
            array[null, 'CD55']
        ) as l (account_code, amount_local, cash_flow_line)
    where p.payment_date <= ctx.as_of_date
)

select
    journal_id,
    journal_type,
    entity_id,
    cast(null as varchar) as store_id,
    posting_date,
    journal_id as document_id,
    account_code,
    amount_local,
    cast(null as double) as amount_eur_override,
    cash_flow_line
from (
    select * from accrual_lines
    union all
    select * from payment_lines
) as all_lines
