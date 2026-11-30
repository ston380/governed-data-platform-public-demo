-- Every distinct customer profile version, kept as history for the SCD2 dim_customer.
{{ config(unique_key=['customer_id', 'updated_at']) }}

with src as (
    select * from {{ source('bronze', 'customers') }}
    {{ new_dlt_loads_only() }}
),

ranked as (
    select
        *,
        row_number() over (
            partition by customer_id, updated_at order by _dlt_load_id desc
        ) as rn
    from src
)

select
    customer_id,
    trim(first_name) as first_name,
    trim(last_name) as last_name,
    lower(trim(email)) as email,
    city,
    upper(country_code) as country_code,
    home_store_id,
    segment,
    cast(marketing_opt_in as boolean) as marketing_opt_in,
    cast(birth_year as integer) as birth_year,
    cast(signup_date as date) as signup_date,
    {{ to_ts('created_at') }} as created_at,
    {{ to_ts('updated_at') }} as updated_at,
    _dlt_load_id
from ranked
where rn = 1
