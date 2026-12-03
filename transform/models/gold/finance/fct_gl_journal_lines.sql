-- Grain: one general-ledger line (journal x account). Every journal balances in the entity's
-- currency. amount is debit-positive.
--
-- Translation to EUR (IAS 21), done line by line here so that every later figure adds up:
--   * income, expenses and cash flows: the ECB rate of the posting date (the actual rate, which
--     IAS 21 prefers to a monthly average). Sales and cost of goods sold carry the EUR amounts of
--     fct_sales (gl_sales), so they match the sales report to the cent;
--   * share capital and the parent's investments: the historical EUR amount paid in;
--   * intercompany fees: the invoiced EUR amount, so both sides eliminate exactly;
--   * opening retained earnings: the balancing figure, so the translation reserve starts at zero
--     on the opening date (as IFRS 1 allows on transition).
-- Assets and liabilities are re-translated at the closing rate in fct_trial_balance; the
-- difference is the translation reserve.
{{ config(partitioned_by=['month(posting_date)']) }}

with lines as (
    {% for p in ['gl_opening', 'gl_pretax', 'gl_income_tax'] %}
        select
            {{ gl_columns() }}
        from {{ ref(p) }}
        {% if not loop.last %}union all{% endif %}
    {% endfor %}
),

translated as (
    select
        l.*,
        e.currency_code,
        fx.eur_rate,
        coalesce(l.amount_eur_override, cast(l.amount_local as double) / fx.eur_rate) as amount_eur_raw
    from lines as l
    inner join {{ ref('slv_legal_entities') }} as e on l.entity_id = e.entity_id
    left join {{ ref('slv_fx_rates_daily') }} as fx
        on e.currency_code = fx.currency_code and l.posting_date = fx.rate_date
    where l.amount_local != 0
),

balanced as (
    select
        *,
        case
            when journal_type = 'opening_balance' and account_code = '2090'
                then -sum(if(account_code = '2090', 0, amount_eur_raw)) over (partition by journal_id)
            else amount_eur_raw
        end as amount_eur
    from translated
)

select
    {{ surrogate_key(['journal_id', 'account_code']) }} as journal_line_id,
    journal_id,
    journal_type,
    document_id,
    entity_id,
    store_id as store_key,
    posting_date,
    cast(date_format(posting_date, '%Y%m%d') as integer) as date_key,
    account_code,
    currency_code,
    amount_local,
    eur_rate,
    amount_eur,
    cash_flow_line
from balanced
