-- Layout of the financial statements (seeds/statement_lines.csv): order, subtotals and totals.
-- line_label is the name as reports show it: detail lines indented by two em spaces (U+2003,
-- which reports don't collapse), subtotals and totals flush left, headings in capitals.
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
    case
        when line_type = 'heading' then upper(line_name)
        when line_type in ('detail', 'opening') then concat(chr(8195), chr(8195), line_name)
        else line_name
    end as line_label,
    sort_order,
    line_type,
    line_type in ('subtotal', 'total', 'closing') as is_subtotal,
    rollup_from,
    rollup_to
from {{ ref('statement_lines') }}
