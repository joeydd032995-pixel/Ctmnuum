"""Emit the v1.2 required trace tree and measure critical-path coverage.

Span names are [V12]. The parent/child shape follows the report's tree.
Coverage is the fraction of required span names present in an export.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Span, Tracer

from packages.continuum_telemetry.redaction import redact_attributes

# [V12] required trace tree, parent -> children
REQUIRED_TRACE_TREE: dict[str, tuple[str, ...]] = {
    "continuum.run": (
        "continuum.context.compile",
        "continuum.plan",
        "continuum.agent.run",
        "continuum.evidence.verify",
        "continuum.falsify",
        "continuum.synthesize",
        "continuum.evaluate",
        "continuum.tool.execute",
        "continuum.sandbox.execute",
        "continuum.artifact.put",
        "continuum.memory.commit",
    ),
    "continuum.context.compile": (
        "continuum.memory.vector_search",
        "continuum.memory.lexical_search",
        "continuum.memory.graph_search",
        "continuum.memory.rerank",
    ),
    "continuum.agent.run": ("gen_ai.client",),
}

REQUIRED_SPAN_NAMES: tuple[str, ...] = (
    "continuum.run",
    "continuum.context.compile",
    "continuum.memory.vector_search",
    "continuum.memory.lexical_search",
    "continuum.memory.graph_search",
    "continuum.memory.rerank",
    "continuum.plan",
    "continuum.agent.run",
    "gen_ai.client",
    "continuum.evidence.verify",
    "continuum.falsify",
    "continuum.synthesize",
    "continuum.evaluate",
    "continuum.tool.execute",
    "continuum.sandbox.execute",
    "continuum.artifact.put",
    "continuum.memory.commit",
)

COVERAGE_GATE = 0.95


@dataclass(frozen=True, slots=True)
class ExportedSpan:
    name: str
    attributes: dict[str, object]


def _emit_children(tracer: Tracer, parent_name: str) -> None:
    for child in REQUIRED_TRACE_TREE.get(parent_name, ()):
        with tracer.start_as_current_span(child) as span:
            _set_safe_attributes(span, {"continuum.span": child})
            _emit_children(tracer, child)


def _set_safe_attributes(span: Span, attributes: dict[str, object]) -> None:
    for key, value in redact_attributes(attributes).items():
        if isinstance(value, (str, bool, int, float)):
            span.set_attribute(key, value)


def emit_required_trace_tree(
    attributes: dict[str, object] | None = None,
) -> list[ExportedSpan]:
    """Emit the required tree into an in-memory exporter and return the spans."""

    exporter = InMemorySpanExporter()
    provider = TracerProvider(resource=Resource.create({"service.name": "continuum"}))
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("continuum.foundation")
    incoming = dict(attributes or {})
    incoming.setdefault("raw prompts", "must-not-export")
    with tracer.start_as_current_span("continuum.run") as root:
        _set_safe_attributes(root, redact_attributes(incoming))
        _emit_children(tracer, "continuum.run")
    provider.force_flush()
    exported = [
        ExportedSpan(name=span.name, attributes=dict(span.attributes or {}))
        for span in exporter.get_finished_spans()
    ]
    provider.shutdown()
    return exported


def span_coverage(spans: Sequence[ExportedSpan] | Iterable[ExportedSpan]) -> float:
    present = {span.name for span in spans}
    required = set(REQUIRED_SPAN_NAMES)
    if not required:
        return 0.0
    return len(present & required) / len(required)
