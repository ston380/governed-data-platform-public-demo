{#
  Straight-line depreciation: an asset is first charged at the end of the month after the one it
  was bought in. Returns how many monthly charges have been made by `at_date` (a charge falls on
  each month end).
#}
{% macro depreciation_months(acquired_date, at_date) -%}
    greatest(
        date_diff('month', date_trunc('month', {{ acquired_date }}), date_trunc('month', {{ at_date }}))
        - if({{ at_date }} = last_day_of_month({{ at_date }}), 0, 1),
        0
    )
{%- endmacro %}

{# The standard column list of a general-ledger posting, so the posting models union cleanly. #}
{% macro gl_columns() -%}
    journal_id,
    journal_type,
    entity_id,
    store_id,
    posting_date,
    document_id,
    account_code,
    amount_local,
    amount_eur_override,
    cash_flow_line
{%- endmacro %}
