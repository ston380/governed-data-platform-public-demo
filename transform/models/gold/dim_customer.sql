-- SCD Type 2 customer dimension built from every profile version in silver.
-- The first version is valid from 1900-01-01, so an order placed just before the profile
-- timestamp still matches. Guest checkouts map to the unknown member (customer_key = '-1').
-- Data minimisation: no direct identifiers (names, email). They stay in silver
-- (slv_customer_versions); gold and Power BI carry only what the report needs.
with versions as (
    select
        *,
        lead(updated_at) over (partition by customer_id order by updated_at) as next_updated_at,
        row_number() over (partition by customer_id order by updated_at) as version_number
    from {{ ref('slv_customer_versions') }}
),

scd as (
    select
        {{ surrogate_key(['customer_id', 'updated_at']) }} as customer_key,
        customer_id,
        city,
        country_code,
        home_store_id,
        segment,
        marketing_opt_in,
        birth_year,
        case
            when year(current_date) - birth_year < 25 then '18-24'
            when year(current_date) - birth_year < 35 then '25-34'
            when year(current_date) - birth_year < 45 then '35-44'
            when year(current_date) - birth_year < 55 then '45-54'
            else '55+'
        end as age_band,
        signup_date,
        version_number,
        case
            when version_number = 1 then cast(timestamp '1900-01-01 00:00:00' as timestamp(6))
            else updated_at
        end as valid_from,
        coalesce(next_updated_at, cast(timestamp '9999-12-31 00:00:00' as timestamp(6))) as valid_to,
        next_updated_at is null as is_current
    from versions
)

select * from scd

union all

select
    '-1' as customer_key,
    'GUEST' as customer_id,
    cast(null as varchar) as city,
    cast(null as varchar) as country_code,
    cast(null as varchar) as home_store_id,
    'Guest' as segment,
    false as marketing_opt_in,
    cast(null as integer) as birth_year,
    'Unknown' as age_band,
    cast(null as date) as signup_date,
    1 as version_number,
    cast(timestamp '1900-01-01 00:00:00' as timestamp(6)) as valid_from,
    cast(timestamp '9999-12-31 00:00:00' as timestamp(6)) as valid_to,
    true as is_current
