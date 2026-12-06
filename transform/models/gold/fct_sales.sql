-- Grain: one row per order line. Amounts in local currency and in EUR (daily ECB rate).
-- net_revenue_eur and gross_margin_eur count completed orders only. Returned and
-- cancelled lines stay in the table with their status.
{{ config(partitioned_by=['month(order_date)']) }}

with lines as (
    select * from {{ ref('slv_order_lines') }}
),

orders as (
    select * from {{ ref('slv_orders') }}
),

fx as (
    select * from {{ ref('slv_fx_rates_daily') }}
),

product_versions as (
    select
        product_id,
        price_version,
        unit_cost_eur,
        case
            when price_version = min(price_version) over (partition by product_id)
                then cast(timestamp '1900-01-01 00:00:00' as timestamp(6))
            else valid_from
        end as valid_from,
        coalesce(
            lead(valid_from) over (partition by product_id order by price_version),
            cast(timestamp '9999-12-31 00:00:00' as timestamp(6))
        ) as valid_to
    from {{ ref('slv_product_versions') }}
),

customers as (
    select
        customer_key,
        customer_id,
        valid_from,
        valid_to
    from {{ ref('dim_customer') }}
    where customer_key != '-1'
),

joined as (
    select
        l.order_line_id,
        l.order_id,
        l.line_number,
        o.order_date,
        o.ordered_at,
        coalesce(c.customer_key, '-1') as customer_key,
        -- from dim_customer, so an erased customer becomes GUEST when dim_customer+ is rebuilt
        coalesce(c.customer_id, 'GUEST') as customer_id,
        l.product_id as product_key,
        o.store_id as store_key,
        o.channel,
        -- display name for reports; a new raw value stays null and fails the not_null test
        case o.channel
            when 'in_store' then 'In store'
            when 'mobile_app' then 'Mobile app'
            when 'web' then 'Web'
        end as channel_name,
        o.payment_method,
        o.order_status,
        o.order_status = 'completed' as is_completed,
        l.currency_code,
        l.quantity,
        l.unit_price as unit_price_local,
        l.discount_amount as discount_amount_local,
        l.line_amount as line_amount_local,
        fx.eur_rate,
        cast(l.line_amount / fx.eur_rate as decimal(14, 2)) as line_amount_eur,
        cast(l.discount_amount / fx.eur_rate as decimal(14, 2)) as discount_amount_eur,
        cast(pv.unit_cost_eur * l.quantity as decimal(14, 2)) as cost_eur
    from lines as l
    inner join orders as o on l.order_id = o.order_id
    left join fx on o.order_date = fx.rate_date and l.currency_code = fx.currency_code
    left join product_versions as pv
        on
            l.product_id = pv.product_id
            and o.ordered_at >= pv.valid_from
            and o.ordered_at < pv.valid_to
    left join customers as c
        on
            o.customer_id = c.customer_id
            and o.ordered_at >= c.valid_from
            and o.ordered_at < c.valid_to
)

select
    cast(date_format(order_date, '%Y%m%d') as integer) as date_key,
    *,
    case when is_completed then line_amount_eur else 0 end as net_revenue_eur,
    case when is_completed then line_amount_eur - cost_eur else 0 end as gross_margin_eur
from joined
