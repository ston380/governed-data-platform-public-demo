-- The trial balance of every entity sums to zero at every month end, in its own currency.
select
    entity_id,
    month_end_date,
    sum(closing_local) as total
from {{ ref('fct_trial_balance') }}
group by 1, 2
having sum(closing_local) != 0
