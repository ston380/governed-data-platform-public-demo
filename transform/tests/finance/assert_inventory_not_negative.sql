-- Stock on hand never goes negative (a sign that purchases and cost of sales have drifted apart).
{{ config(severity='warn') }}

select
    entity_id,
    month_end_date,
    closing_local
from {{ ref('fct_trial_balance') }}
where account_code = '1400' and closing_local < 0
