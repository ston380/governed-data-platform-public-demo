-- Layout of the financial statements (seeds/statement_lines.csv): order, subtotals and totals.
select
    line_code as statement_line_key,
    statement,
    case statement
        when 'PL' then 'Income statement'
        when 'BS' then 'Balance sheet'
        when 'CFD' then 'Cash flow statement (direct)'
        when 'CFI' then 'Cash flow statement (indirect)'
    end as statement_name,
    case statement when 'PL' then 1 when 'BS' then 2 when 'CFD' then 3 else 4 end as statement_order,
    line_code,
    line_name,
    sort_order,
    line_type,
    line_type in ('subtotal', 'total', 'closing') as is_subtotal,
    rollup_from,
    rollup_to
from {{ ref('statement_lines') }}
