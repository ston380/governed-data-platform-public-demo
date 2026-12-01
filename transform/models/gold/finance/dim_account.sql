-- Chart of accounts with its mapping to statement lines (seeds/chart_of_accounts.csv).
select
    a.account_code as account_key,
    a.account_code,
    concat(a.account_code, ' ', a.account_name) as account_label,
    a.account_name,
    a.account_type,
    a.statement,
    a.statement_line,
    l.line_name as statement_line_name,
    a.indirect_cash_flow_line,
    a.is_intercompany
from {{ ref('chart_of_accounts') }} as a
left join {{ ref('statement_lines') }} as l on a.statement_line = l.line_code
