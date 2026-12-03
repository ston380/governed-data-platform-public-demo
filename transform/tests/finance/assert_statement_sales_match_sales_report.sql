-- The income statement's revenue (PL10) and cost of goods sold (PL20) equal the sales report in
-- EUR to the cent, per entity and month, also for entities that keep their books in another
-- currency. Reports put the two side by side (the country tooltip's net margin next to its net
-- revenue), so both must use the same EUR conversion: the order lines' amounts in fct_sales.
with ctx as (
    select * from {{ ref('gl_context') }}
),

sales as (
    select
        se.entity_id,
        date_trunc('month', f.order_date) as month_start,
        sum(f.net_revenue_eur) as revenue_eur,
        sum(f.cost_eur) as cogs_eur
    from {{ ref('fct_sales') }} as f
    inner join {{ ref('gl_store_entities') }} as se on f.store_key = se.store_id
    cross join ctx
    where
        f.is_completed
        and f.order_date > ctx.opening_date
        and f.order_date <= ctx.as_of_date
    group by 1, 2
),

statements as (
    select
        entity_id,
        date_trunc('month', month_end_date) as month_start,
        sum(if(line_code = 'PL10', amount_eur, 0)) as revenue_eur,
        -sum(if(line_code = 'PL20', amount_eur, 0)) as cogs_eur
    from {{ ref('fct_financial_statements') }}
    where line_code in ('PL10', 'PL20')
    group by 1, 2
)

select
    coalesce(s.entity_id, st.entity_id) as entity_id,
    coalesce(s.month_start, st.month_start) as month_start,
    s.revenue_eur as sales_revenue_eur,
    st.revenue_eur as statement_revenue_eur,
    s.cogs_eur as sales_cogs_eur,
    st.cogs_eur as statement_cogs_eur
from sales as s
full outer join statements as st on s.entity_id = st.entity_id and s.month_start = st.month_start
where
    abs(coalesce(s.revenue_eur, 0) - coalesce(st.revenue_eur, 0)) > 0.005
    or abs(coalesce(s.cogs_eur, 0) - coalesce(st.cogs_eur, 0)) > 0.005
