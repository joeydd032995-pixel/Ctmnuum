"""FND-OTEL-001: required trace tree, redaction, and metric dimensions.

Literal span names, prohibited attributes, and metric names come from the v1.2
report, not from the telemetry package under test.
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs/source/continuum-v1.2-implementation-specification-report.md"

# [V12] required trace tree
V12_SPANS: tuple[str, ...] = (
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

V12_PROHIBITED: tuple[str, ...] = (
    "raw prompts",
    "raw source bodies",
    "full personal data",
    "credentials",
    "access tokens",
    "API keys",
    "private connector payloads",
)

V12_METRICS: tuple[tuple[str, str], ...] = (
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


class OtelLiteralSourceTests(unittest.TestCase):
    def test_v12_report_still_lists_the_required_spans_metrics_and_prohibitions(self) -> None:
        text = REPORT.read_text(encoding="utf-8")
        for name in V12_SPANS:
            self.assertIn(name, text, name)
        for name in V12_PROHIBITED:
            self.assertIn(name, text, name)
        for name, kind in V12_METRICS:
            self.assertIn(f"`{name}`", text, name)
            self.assertIn(kind, text, kind)


class OtelFoundationTests(unittest.TestCase):
    def test_required_trace_tree_is_emitted_and_coverage_is_at_least_95_percent(self) -> None:
        from packages.continuum_telemetry.tracing import emit_required_trace_tree, span_coverage

        exported = emit_required_trace_tree()
        names = {span.name for span in exported}
        for required in V12_SPANS:
            self.assertIn(required, names)
        coverage = span_coverage(exported)
        self.assertGreaterEqual(coverage, 0.95)
        for span in exported:
            self.assertNotIn("raw prompts", span.attributes)
            self.assertNotIn("must-not-export", span.attributes.values())

    def test_missing_critical_span_drops_coverage_below_the_gate(self) -> None:
        from packages.continuum_telemetry.tracing import emit_required_trace_tree, span_coverage

        exported = [span for span in emit_required_trace_tree() if span.name != "continuum.run"]
        self.assertLess(span_coverage(exported), 0.95)

    def test_prohibited_attributes_are_redacted_from_spans_logs_and_metrics(self) -> None:
        from packages.continuum_telemetry.redaction import redact_attributes, redact_log_record

        dirty = {
            "raw prompts": "secret plan",
            "raw source bodies": "document",
            "full personal data": "Jane Doe",
            "credentials": "hunter2",
            "access tokens": "tok_live",
            "API keys": "sk-test",
            "private connector payloads": "{connector:1}",
            "continuum.workspace_id": "ws-1",
        }
        clean = redact_attributes(dirty)
        for key in V12_PROHIBITED:
            self.assertNotIn(key, clean)
            self.assertNotIn(dirty[key], clean.values())
        self.assertEqual(clean["continuum.workspace_id"], "ws-1")
        logged = redact_log_record(dirty)
        for key in V12_PROHIBITED:
            self.assertNotIn(key, logged)
            self.assertNotIn(dirty[key], logged.values())
        self.assertEqual(logged["continuum.workspace_id"], "ws-1")

    def test_prohibited_attribute_aliases_are_redacted(self) -> None:
        from packages.continuum_telemetry.redaction import redact_attributes, redact_log_record
        from packages.continuum_telemetry.tracing import emit_required_trace_tree

        aliases = {
            "api_key": "sk-alias",
            "access_token": "tok-alias",
            "credential": "cred-alias",
            "password": "pw-alias",
            "Authorization": "Bearer alias",
            "raw_prompt": "prompt-alias",
            "gen_ai.prompt": "genai-alias",
            "email": "jane@example.com",
            "continuum.workspace_id": "ws-1",
        }
        clean = redact_attributes(aliases)
        logged = redact_log_record(aliases)
        for key, value in aliases.items():
            if key == "continuum.workspace_id":
                continue
            self.assertNotIn(key, clean, key)
            self.assertNotIn(value, clean.values(), value)
            self.assertNotIn(key, logged, key)
            self.assertNotIn(value, logged.values(), value)
        self.assertEqual(clean["continuum.workspace_id"], "ws-1")
        span_attributes: dict[str, object] = dict(aliases)
        exported = emit_required_trace_tree(attributes=span_attributes)
        for span in exported:
            for key, value in aliases.items():
                if key == "continuum.workspace_id":
                    continue
                self.assertNotIn(key, span.attributes, key)
                self.assertNotIn(value, span.attributes.values(), value)

    def test_camel_case_nested_and_suffixed_prohibited_keys_are_redacted(self) -> None:
        from packages.continuum_telemetry.redaction import redact_attributes, redact_log_record

        dirty = {
            "apiKey": "sk-camel",
            "accessToken": "tok-camel",
            "x-api-key": "sk-header",
            "client_secret": "cs-alias",
            "refresh_token": "rt-alias",
            "passwd": "pw-short",
            "db.password": "db-secret",
            "http.request.header.authorization": "Bearer nested",
            "user.email": "jane@example.com",
            "phone": "555-0100",
            "ssn": "000-00-0000",
            "gen_ai.input.messages": "raw prompt body",
            "context": {"password": "nested-secret", "continuum.workspace_id": "ws-1"},
            "continuum.workspace_id": "ws-1",
        }
        clean = redact_attributes(dirty)
        logged = redact_log_record(dirty)
        for payload in (clean, logged):
            for key in dirty:
                if key in {"context", "continuum.workspace_id"}:
                    continue
                self.assertNotIn(key, payload, key)
            self.assertEqual(payload["continuum.workspace_id"], "ws-1")
            nested = payload["context"]
            self.assertIsInstance(nested, dict)
            self.assertNotIn("password", nested)
            self.assertNotIn("nested-secret", nested.values())
            self.assertEqual(nested["continuum.workspace_id"], "ws-1")

    def test_required_metrics_export_without_run_or_user_id_dimensions(self) -> None:
        from packages.continuum_telemetry.metrics import (
            export_required_metrics,
            metric_dimension_names,
        )

        exported = export_required_metrics(
            dimensions={"continuum.workspace_plan": "team", "run_id": "run-1", "user_id": "user-1"}
        )
        names = {(item.name, item.kind) for item in exported}
        for required in V12_METRICS:
            self.assertIn(required, names)
        dimensions = metric_dimension_names(exported)
        self.assertNotIn("run_id", dimensions)
        self.assertNotIn("user_id", dimensions)
        self.assertIn("continuum.workspace_plan", dimensions)

    def test_run_id_dimension_is_rejected(self) -> None:
        from packages.continuum_telemetry.metrics import MetricDimensionError, record_metric

        with self.assertRaises(MetricDimensionError):
            record_metric(
                "continuum_runs_total",
                1,
                dimensions={"run_id": "run-1"},
            )

    def test_identity_dimension_aliases_are_rejected(self) -> None:
        from packages.continuum_telemetry.metrics import (
            MetricDimensionError,
            export_required_metrics,
            metric_dimension_names,
            record_metric,
        )

        aliases = (
            "runId",
            "userId",
            "run-id",
            "RUN_ID",
            "continuum.run_id",
            "continuum.user_id",
        )
        for alias in aliases:
            with self.subTest(alias=alias), self.assertRaises(MetricDimensionError):
                record_metric(
                    "continuum_runs_total",
                    1,
                    dimensions={alias: "id-1"},
                )
        exported = export_required_metrics(
            dimensions={
                "continuum.workspace_plan": "team",
                "runId": "run-1",
                "userId": "user-1",
                "continuum.run_id": "run-2",
            }
        )
        dimensions = metric_dimension_names(exported)
        for alias in ("runId", "userId", "continuum.run_id"):
            self.assertNotIn(alias, dimensions)
        self.assertIn("continuum.workspace_plan", dimensions)

    def test_personal_data_metric_dimension_is_rejected(self) -> None:
        from packages.continuum_telemetry.metrics import MetricDimensionError, record_metric

        with self.assertRaises(MetricDimensionError):
            record_metric(
                "continuum_runs_total",
                1,
                dimensions={"email": "jane@example.com"},
            )

    def test_prohibited_metric_dimension_is_rejected(self) -> None:
        from packages.continuum_telemetry.metrics import MetricDimensionError, record_metric

        with self.assertRaises(MetricDimensionError):
            record_metric(
                "continuum_runs_total",
                1,
                dimensions={"raw_prompts": "secret plan"},
            )

    def test_recorded_metric_value_comes_from_the_sdk_not_a_constant(self) -> None:
        from packages.continuum_telemetry.metrics import record_metric

        exported = record_metric(
            "continuum_runs_total",
            7,
            dimensions={"continuum.workspace_plan": "team"},
        )
        self.assertEqual(exported.name, "continuum_runs_total")
        self.assertEqual(exported.value, 7.0)
        self.assertEqual(exported.dimensions["continuum.workspace_plan"], "team")


if __name__ == "__main__":
    unittest.main()
