{#
  Iceberg housekeeping for the incremental (silver) tables, run weekly by the pipeline:
    dbt run-operation iceberg_maintenance
  OPTIMIZE compacts the small files left by daily merges. VACUUM expires old snapshots and
  removes orphan files according to the table's vacuum_max_snapshot_age_seconds property.
#}
{% macro iceberg_maintenance(layers=['silver'], dry_run=false) %}
    {% for node in graph.nodes.values()
        if node.resource_type == 'model'
        and node.config.materialized == 'incremental'
        and node.fqn[1] in layers %}
        {% set relation = node.schema ~ '.' ~ node.alias %}
        {% for stmt in ['optimize ' ~ relation ~ ' rewrite data using bin_pack', 'vacuum ' ~ relation] %}
            {% do log('iceberg_maintenance: ' ~ stmt, info=true) %}
            {% if not dry_run %}{% do run_query(stmt) %}{% endif %}
        {% endfor %}
    {% endfor %}
{% endmacro %}

{# Drop the per-run CI Glue databases (and their tables) created by `--target ci`. #}
{% macro drop_ci_schemas() %}
    {% if target.name != 'ci' %}
        {{ exceptions.raise_compiler_error('drop_ci_schemas only runs with --target ci') }}
    {% endif %}
    {% for layer in ['silver', 'gold'] %}
        {% set schema = generate_schema_name(layer, none) %}
        {% do log('dropping ' ~ schema, info=true) %}
        {% do adapter.drop_schema(api.Relation.create(database=target.database, schema=schema)) %}
    {% endfor %}
{% endmacro %}
