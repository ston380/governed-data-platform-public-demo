-- Payroll: net pay leaves the bank on the pay date. Withholding tax and employer contributions
-- are owed to the authorities and paid on the 12th of the following month.
with ctx as (
    select * from {{ ref('gl_context') }}
),

runs as (
    select
        r.*,
        cast(r.withholding_tax + r.employer_contributions as decimal(18, 2)) as liabilities,
        date_add('day', 11, date_add('month', 1, date_trunc('month', r.pay_date))) as remittance_date
    from {{ ref('slv_payroll_runs') }} as r
    cross join ctx
    where r.pay_date <= ctx.as_of_date
),

pay_lines as (
    select
        r.payroll_run_id as journal_id,
        'payroll' as journal_type,
        r.entity_id,
        r.store_id,
        r.pay_date as posting_date,
        r.payroll_run_id as document_id,
        l.account_code,
        l.amount_local,
        l.cash_flow_line
    from runs as r
    cross join unnest(
        array['5000', '5100', '1900', '2700'],
        array[
            r.gross_salaries, r.employer_contributions, cast(-r.net_pay as decimal(18, 2)),
            cast(-r.liabilities as decimal(18, 2))
        ],
        array[null, null, 'CD30', null]
    ) as l (account_code, amount_local, cash_flow_line)
),

remittance_lines as (
    select
        concat(r.payroll_run_id, '-TAX') as journal_id,
        'payroll_remittance' as journal_type,
        r.entity_id,
        r.store_id,
        r.remittance_date as posting_date,
        r.payroll_run_id as document_id,
        l.account_code,
        l.amount_local,
        l.cash_flow_line
    from runs as r
    cross join ctx
    cross join
        unnest(
            array['2700', '1900'],
            array[r.liabilities, cast(-r.liabilities as decimal(18, 2))],
            array[null, 'CD30']
        ) as l (account_code, amount_local, cash_flow_line)
    where r.remittance_date <= ctx.as_of_date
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
    select * from pay_lines
    union all
    select * from remittance_lines
) as all_lines
