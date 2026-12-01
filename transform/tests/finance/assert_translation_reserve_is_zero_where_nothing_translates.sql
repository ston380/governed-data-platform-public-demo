-- The translation reserve (BS66) is the balancing figure of each translated balance sheet, so
-- assert_balance_sheets_balance can't catch a translation error in EUR: it would land in the
-- reserve. Check the reserve where it must be zero:
--   * entities that keep their books in EUR (the parent and the Finnish subsidiary): nothing is
--     translated, so any reserve is a bug in the EUR amounts;
--   * the opening balance sheet (when the opening date is a month end, as with the 1st-of-month
--     start date): everything is translated at the opening rate, and IFRS 1 lets the reserve
--     start at zero.
with ctx as (
    select opening_date from {{ ref('gl_context') }}
),

reserve as (
    select
        f.entity_id,
        f.month_end_date,
        e.currency_code,
        f.amount_eur
    from {{ ref('fct_financial_statements') }} as f
    inner join {{ ref('slv_legal_entities') }} as e on f.entity_id = e.entity_id
    where f.line_code = 'BS66'
)

select r.*
from reserve as r
cross join ctx
where
    (r.currency_code = 'EUR' or r.month_end_date = ctx.opening_date)
    and abs(r.amount_eur) > 0.05
