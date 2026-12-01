-- Revenue in the ledger equals completed sales in fct_sales, per store and month, in the store's
-- currency, so the income statement ties to the sales report.
with ledger as (
    select
        store_key,
        date_trunc('month', posting_date) as month_start,
        -sum(amount_local) as revenue
    from {{ ref('fct_gl_journal_lines') }}
    where account_code = '3000'
    group by 1, 2
),

sales as (
    select
        store_key,
        date_trunc('month', order_date) as month_start,
        sum(line_amount_local) as revenue
    from {{ ref('fct_sales') }}
    where is_completed and order_date <= (select max(o.order_date) from {{ ref('slv_orders') }} as o)
    group by 1, 2
)

select
    coalesce(l.store_key, s.store_key) as store_key,
    coalesce(l.month_start, s.month_start) as month_start,
    l.revenue as ledger_revenue,
    s.revenue as sales_revenue
from ledger as l
full outer join sales as s on l.store_key = s.store_key and l.month_start = s.month_start
where coalesce(l.revenue, 0) != coalesce(s.revenue, 0)
