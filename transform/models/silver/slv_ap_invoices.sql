-- Supplier invoices for operating costs. Paid in full on the due date (see fct_gl_journal_lines).
{{ config(unique_key='invoice_id', partitioned_by=['month(invoice_date)']) }}

with src as (
    select * from {{ source('bronze', 'erp_ap_invoices') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (partition by invoice_id order by _dlt_load_id desc) as rn
    from src
)

select
    invoice_id,
    entity_id,
    store_id,
    supplier_name,
    expense_type,
    cast(account_code as varchar) as account_code,
    cast(invoice_date as date) as invoice_date,
    cast(due_date as date) as due_date,
    cast(net_amount as decimal(18, 2)) as net_amount,
    cast(vat_amount as decimal(18, 2)) as vat_amount,
    cast(gross_amount as decimal(18, 2)) as gross_amount,
    upper(currency_code) as currency_code,
    _dlt_load_id
from ranked
where rn = 1
