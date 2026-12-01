-- Every journal balances: debits equal credits in the entity's currency (exactly) and in EUR.
select
    journal_id,
    sum(amount_local) as total_local,
    sum(amount_eur) as total_eur
from {{ ref('fct_gl_journal_lines') }}
group by 1
having sum(amount_local) != 0 or abs(sum(amount_eur)) > 0.01
