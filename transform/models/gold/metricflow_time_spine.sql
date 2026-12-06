{{ config(materialized='view') }}

-- The semantic layer's time spine: dim_date up to the last sales date. Rolling, to-date and offset
-- metrics take their days from the spine, so they stop where the data stops (like _Last Sales Date
-- in Power BI) instead of running into dim_date's year ahead. A view: no storage, always current.
select d.calendar_date as date_day
from {{ ref('dim_date') }} as d
where d.calendar_date <= (select max(s.order_date) from {{ ref('fct_sales') }} as s)
