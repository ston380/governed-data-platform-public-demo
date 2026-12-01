-- Dates every posting model needs. as_of_date is the latest day with sales: nothing is posted after
-- it, so payments that fall due later (supplier invoices, VAT, tax) stay open on the balance sheet.
select
    (select max(order_date) from {{ ref('slv_orders') }}) as as_of_date,
    (select min(balance_date) from {{ ref('slv_opening_balances') }}) as opening_date
