"""MetricFlow as a SQL compiler: a checked query in, Athena SQL out.

No dbt and no database connection: MetricFlow only plans and renders the SQL from the semantic
manifest, and athena.py runs it. That keeps the Lambda small (MetricFlow and its few dependencies)
and the planning fast (milliseconds once the engine is loaded).
"""

from __future__ import annotations

from datetime import datetime, time

from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlEngine
from metricflow.sql.render.athena import AthenaSqlPlanRenderer
from metricflow_semantics.model.dbt_manifest_parser import parse_manifest_from_dbt_generated_manifest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

from chat.query import Query


class _CompileOnly:
    """The SqlClient MetricFlow needs for rendering; it never runs anything."""

    sql_engine_type = SqlEngine.ATHENA
    sql_plan_renderer = AthenaSqlPlanRenderer()

    def query(self, *args, **kwargs):
        raise RuntimeError("compile only: athena.py runs the SQL")

    execute = dry_run = query

    def close(self) -> None:
        pass

    def render_bind_parameter_key(self, key: str) -> str:
        return f":{key}"


class Compiler:
    def __init__(self, manifest_json: str):
        manifest = parse_manifest_from_dbt_generated_manifest(manifest_json_string=manifest_json)
        self._engine = MetricFlowEngine(SemanticManifestLookup(manifest), _CompileOnly())

    def reach(self, metric: str) -> frozenset[str]:
        """The group-bys MetricFlow can join to the metric (metric_time at day grain among them)."""
        return frozenset(d.dunder_name for d in self._engine.simple_dimensions_for_metrics([metric]))

    def sql(self, q: Query) -> str:
        """Athena SQL for the query. Raises MetricFlow's errors for combinations it can't join."""
        request = MetricFlowQueryRequest.create(
            metric_names=list(q.metrics),
            group_by_names=list(q.group_by) or None,
            # time constraints, not a where filter, so cumulative windows still look back
            time_constraint_start=datetime.combine(q.date_from, time.min) if q.date_from else None,
            time_constraint_end=datetime.combine(q.date_to, time.min) if q.date_to else None,
            order_by_names=list(q.order_by) or None,
            limit=q.limit,
        )
        return self._engine.explain(request).sql_statement.sql
