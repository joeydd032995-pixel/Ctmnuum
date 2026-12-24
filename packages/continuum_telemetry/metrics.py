"""Export the v1.2 required metrics through the OpenTelemetry SDK.

Metric names and types are [V12]. Run IDs, user IDs, and prohibited attributes
MUST NOT be dimensions.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from packages.continuum_telemetry.redaction import is_prohibited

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


def _compact_dimension(key: str) -> str:
    return "".join(ch for ch in key.lower() if ch.isalnum())


def is_identity_dimension(key: str) -> bool:
    """True for run/user identity keys, including camelCase and dotted aliases."""

    compact = _compact_dimension(key)
    return compact.endswith("runid") or compact.endswith("userid")


class MetricDimensionError(ValueError):
    """Raised when a metric is recorded with a forbidden dimension."""


@dataclass(frozen=True, slots=True)
class ExportedMetric:
    name: str
    kind: str
    value: float
    dimensions: dict[str, str] = field(default_factory=dict)


def _clean_dimensions(dimensions: Mapping[str, str] | None) -> dict[str, str]:
    cleaned = dict(dimensions or {})
    forbidden = sorted(
        key
        for key in cleaned
        if key in FORBIDDEN_DIMENSIONS or is_identity_dimension(key) or is_prohibited(key)
    )
    if forbidden:
        raise MetricDimensionError(
            "run IDs, user IDs, and prohibited attributes must not be metric "
            f"dimensions: {forbidden}"
        )
    return cleaned


def _kind_for(name: str) -> str:
    kinds = dict(REQUIRED_METRICS)
    if name not in kinds:
        raise ValueError(f"metric {name!r} is not a required v1.2 metric")
    return kinds[name]


def _collect(reader: InMemoryMetricReader) -> list[ExportedMetric]:
    data = reader.get_metrics_data()
    exported: list[ExportedMetric] = []
    if data is None:
        return exported
    kinds = dict(REQUIRED_METRICS)
    for resource_metrics in data.resource_metrics:
        for scope_metrics in resource_metrics.scope_metrics:
            for metric in scope_metrics.metrics:
                kind = kinds.get(metric.name, "Unknown")
                for point in metric.data.data_points:
                    raw_value = getattr(point, "value", None)
                    if raw_value is None:
                        raw_value = getattr(point, "sum", 0.0)
                    if not isinstance(raw_value, (int, float)):
                        raise TypeError(f"metric {metric.name} exported a non-numeric sample")
                    value = float(raw_value)
                    attributes = {
                        str(key): str(val) for key, val in (point.attributes or {}).items()
                    }
                    exported.append(
                        ExportedMetric(
                            name=metric.name,
                            kind=kind,
                            value=value,
                            dimensions=attributes,
                        )
                    )
    return exported


def record_metric(
    name: str,
    value: float,
    *,
    dimensions: Mapping[str, str] | None = None,
) -> ExportedMetric:
    """Record one sample on an OpenTelemetry instrument and read it back."""

    kind = _kind_for(name)
    cleaned = _clean_dimensions(dimensions)
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    meter = provider.get_meter("continuum.foundation")
    if kind == "Counter":
        meter.create_counter(name).add(value, cleaned)
    elif kind == "Histogram":
        meter.create_histogram(name).record(value, cleaned)
    elif kind == "Gauge":
        meter.create_gauge(name).set(value, cleaned)
    else:
        raise ValueError(f"unsupported metric kind {kind!r}")
    exported = _collect(reader)
    provider.shutdown()
    if not exported:
        raise RuntimeError(f"OpenTelemetry SDK exported no samples for {name}")
    return exported[0]


def export_required_metrics(
    dimensions: Mapping[str, str] | None = None,
) -> list[ExportedMetric]:
    """Record one sample of every required metric through the SDK."""

    incoming = dict(dimensions or {})
    allowed = {
        key: value
        for key, value in incoming.items()
        if key not in FORBIDDEN_DIMENSIONS
        and not is_identity_dimension(key)
        and not is_prohibited(key)
    }
    return [record_metric(name, 1.0, dimensions=allowed) for name, _kind in REQUIRED_METRICS]


def metric_dimension_names(metrics: Iterable[ExportedMetric]) -> set[str]:
    names: set[str] = set()
    for metric in metrics:
        names.update(metric.dimensions)
    return names
