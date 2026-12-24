"""Export the v1.2 required metrics and reject unbounded identity dimensions.

Metric names and types are [V12]. Run IDs and user IDs MUST NOT be dimensions.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

# [V12] required metrics
REQUIRED_METRICS: tuple[tuple[str, str], ...] = (
    ("continuum_runs_total", "Counter"),
    ("continuum_run_duration_seconds", "Histogram"),
    ("continuum_workflow_failures_total", "Counter"),
    ("continuum_activity_retries_total", "Counter"),
    ("continuum_queue_backlog", "Gauge"),
    ("continuum_model_requests_total", "Counter"),
    ("continuum_model_tokens_total", "Counter"),
    ("continuum_model_cost_usd_total", "Counter"),
    ("continuum_context_compile_seconds", "Histogram"),
    ("continuum_memory_query_seconds", "Histogram"),
    ("continuum_tool_executions_total", "Counter"),
    ("continuum_sandbox_violations_total", "Counter"),
    ("continuum_action_approvals_total", "Counter"),
    ("continuum_eval_score", "Gauge"),
    ("continuum_cogs_usd_total", "Counter"),
    ("continuum_event_hash_failures_total", "Counter"),
)

FORBIDDEN_DIMENSIONS: frozenset[str] = frozenset({"run_id", "user_id", "run.id", "user.id"})


class MetricDimensionError(ValueError):
    """Raised when a metric is recorded with a forbidden identity dimension."""


@dataclass(frozen=True, slots=True)
class ExportedMetric:
    name: str
    kind: str
    value: float
    dimensions: dict[str, str] = field(default_factory=dict)


_EXPORT: list[ExportedMetric] = []


def _clean_dimensions(dimensions: Mapping[str, str] | None) -> dict[str, str]:
    cleaned = dict(dimensions or {})
    forbidden = sorted(key for key in cleaned if key in FORBIDDEN_DIMENSIONS)
    if forbidden:
        raise MetricDimensionError(
            f"run IDs and user IDs must not be metric dimensions: {forbidden}"
        )
    return cleaned


def record_metric(
    name: str,
    value: float,
    *,
    dimensions: Mapping[str, str] | None = None,
) -> ExportedMetric:
    kinds = dict(REQUIRED_METRICS)
    if name not in kinds:
        raise ValueError(f"metric {name!r} is not a required v1.2 metric")
    metric = ExportedMetric(
        name=name,
        kind=kinds[name],
        value=float(value),
        dimensions=_clean_dimensions(dimensions),
    )
    _EXPORT.append(metric)
    return metric


def export_required_metrics(
    dimensions: Mapping[str, str] | None = None,
) -> list[ExportedMetric]:
    """Record one sample of every required metric, dropping forbidden dimensions."""

    _EXPORT.clear()
    incoming = dict(dimensions or {})
    allowed = {key: value for key, value in incoming.items() if key not in FORBIDDEN_DIMENSIONS}
    for name, _kind in REQUIRED_METRICS:
        record_metric(name, 1.0, dimensions=allowed)
    return list(_EXPORT)


def metric_dimension_names(metrics: Iterable[ExportedMetric]) -> set[str]:
    names: set[str] = set()
    for metric in metrics:
        names.update(metric.dimensions)
    return names
