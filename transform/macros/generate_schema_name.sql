{#
  Schema (Glue database) naming:
    dev/prod -> sde_<layer>               e.g. sde_silver, sde_gold
    ci       -> ci_<run id>_<layer>       isolated per PR run, dropped after the run
  Set DBT_SCHEMA_PREFIX to override the prefix (e.g. for personal dev sandboxes).
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- set layer = custom_schema_name if custom_schema_name is not none else 'silver' -%}
    {%- set default_prefix = 'ci_' ~ env_var('GITHUB_RUN_ID', 'local') if target.name == 'ci' else 'sde' -%}
    {%- set prefix = env_var('DBT_SCHEMA_PREFIX', default_prefix) -%}
    {{ (prefix ~ '_' ~ layer) | trim | lower }}
{%- endmacro %}
