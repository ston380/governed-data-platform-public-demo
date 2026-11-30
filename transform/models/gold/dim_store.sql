select
    store_id as store_key,
    store_id,
    store_name,
    city,
    country_code,
    case country_code
        when 'FI' then 'Finland'
        when 'SE' then 'Sweden'
        when 'DK' then 'Denmark'
        when 'NO' then 'Norway'
        when 'GB' then 'United Kingdom'
        when 'DE' then 'Germany'
        when 'PL' then 'Poland'
        when 'CH' then 'Switzerland'
        else country_code
    end as country_name,
    case when country_code in ('FI', 'SE', 'DK', 'NO') then 'Nordics' else 'Rest of Europe' end as region,
    currency_code,
    latitude,
    longitude,
    opened_date
from {{ ref('slv_stores') }}
