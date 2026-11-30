{#
  Incremental filter on dlt load ids. _dlt_load_id is a unix-epoch string, one per pipeline run,
  so only bronze rows from loads newer than the latest one already in the target are picked up.
#}
{% macro new_dlt_loads_only(load_id_column='_dlt_load_id') -%}
    {%- if is_incremental() -%}
    where cast({{ load_id_column }} as double) > (
        select coalesce(max(cast(_dlt_load_id as double)), 0) from {{ this }}
    )
    {%- endif -%}
{%- endmacro %}

{# Normalise dlt timestamps to Iceberg-friendly timestamp(6) without time zone (UTC). #}
{% macro to_ts(column) -%}
    cast({{ column }} as timestamp(6))
{%- endmacro %}

{# md5 surrogate key over one or more columns (nulls are tokenised so they stay distinct). #}
{% macro surrogate_key(columns) -%}
    lower(to_hex(md5(to_utf8(concat_ws('|'
    {%- for col in columns -%}
        , coalesce(cast({{ col }} as varchar), '_null_')
    {%- endfor -%}
    )))))
{%- endmacro %}
