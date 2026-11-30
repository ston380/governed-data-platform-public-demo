-- Order header totals must equal the sum of their lines (to within 2 cents of rounding).
select
    o.order_id,
    o.order_total,
    sum(l.line_amount) as lines_total
from {{ ref('slv_orders') }} as o
inner join {{ ref('slv_order_lines') }} as l on o.order_id = l.order_id
group by 1, 2
having abs(o.order_total - sum(l.line_amount)) > 0.02
