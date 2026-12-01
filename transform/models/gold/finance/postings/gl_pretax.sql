-- Every posting except income tax, which is computed from these.
{% set postings = ['gl_sales', 'gl_card_settlements', 'gl_inventory_purchases', 'gl_supplier_invoices',
    'gl_payroll', 'gl_fixed_assets', 'gl_financing', 'gl_intercompany', 'gl_vat_settlements'] %}
{% for p in postings %}
    select
        {{ gl_columns() }}
    from {{ ref(p) }}
    {% if not loop.last %}union all{% endif %}
{% endfor %}
