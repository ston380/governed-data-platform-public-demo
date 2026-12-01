-- Monthly payroll per store and for head office. Withholding tax and employer contributions are
-- paid to the authorities on the 12th of the following month.
{{ config(unique_key='payroll_run_id') }}

with src as (
    select * from {{ source('bronze', 'erp_payroll_runs') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (partition by payroll_run_id order by _dlt_load_id desc) as rn
    from src
)

select
    payroll_run_id,
    entity_id,
    store_id,
    cast(period_month as date) as period_month,
    cast(pay_date as date) as pay_date,
    cast(gross_salaries as decimal(18, 2)) as gross_salaries,
    cast(employer_contributions as decimal(18, 2)) as employer_contributions,
    cast(withholding_tax as decimal(18, 2)) as withholding_tax,
    cast(net_pay as decimal(18, 2)) as net_pay,
    upper(currency_code) as currency_code,
    _dlt_load_id
from ranked
where rn = 1
