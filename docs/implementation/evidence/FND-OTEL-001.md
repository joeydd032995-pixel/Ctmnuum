# Evidence — FND-OTEL-001

Work package: OpenTelemetry and dashboard foundation.

This slice does not touch `FND-DB-001`, `FND-CICD-001`, or `FND-TEMP3-G6`.

## What exists

| Item | Where |
|---|---|
| Required trace tree emitter and coverage | `packages/continuum_telemetry/tracing.py` |
| Prohibited-attribute redaction for traces, logs, and metrics | `packages/continuum_telemetry/redaction.py` |
| Required metrics and dimension guard | `packages/continuum_telemetry/metrics.py` |
| Tests against literal v1.2 names | `tests/unit/test_otel_foundation.py` |
| SDK pin at first use | `pyproject.toml`, `uv.lock`, ADR-0015 (Proposed) |

Dashboards named by v1.2 are not a hard gate of this package and are not claimed.

## TDD RED

Before the telemetry modules existed:

```
python -m unittest tests.unit.test_otel_foundation -v
FAILED (errors=5)
ModuleNotFoundError: No module named 'packages.continuum_telemetry.tracing'
```

After Claude's verification of head `1e29d59`, alias and log tests were added
before the matching implementation:

```
python -m unittest tests.unit.test_otel_foundation -v
FAILED (failures=8, errors=2)
ImportError: cannot import name 'redact_log_record'
AssertionError: MetricDimensionError not raised   # runId, userId, run-id, RUN_ID, continuum.run_id
AssertionError: 'runId' unexpectedly found
```

## GREEN

```
python -m unittest tests.unit.test_otel_foundation -v
Ran 12 tests in 0.067s
OK
```

- Required tree emitted: all 17 `[V12]` span names present; coverage `1.0` ≥ `0.95`.
- Dropping `continuum.run` drops coverage below `0.95`.
- Prohibited attributes and `[DERIVED]` aliases (`api_key`, `access_token`,
  `credential`, `password`, `Authorization`, `raw_prompt`, `gen_ai.prompt`,
  `email`) are stripped from traces and logs; `continuum.workspace_id` is kept.
- All 16 required metrics export through the OpenTelemetry SDK.
- `run_id` / `user_id` and aliases (`runId`, `userId`, `run-id`, `RUN_ID`,
  `continuum.run_id`) are rejected as metric dimensions.
- `record_metric(..., dimensions={"raw_prompts": "..."})` and
  `dimensions={"email": "..."}` raise `MetricDimensionError`.
- `record_metric("continuum_runs_total", 7)` reads `7.0` back from the SDK.

## Sabotage

`is_prohibited` was forced to return `False`.
`test_prohibited_attribute_aliases_are_redacted` failed with
`'api_key' unexpectedly found`. Restored, the suite passed.

`is_identity_dimension` was forced to return `False`.
`test_identity_dimension_aliases_are_rejected` failed with
`MetricDimensionError not raised` for `runId` and the other aliases.
Restored, the suite passed.

## CI on PR #25 head `1e29d59`

Foundation OpenTelemetry, job `otel-foundation` (job id `159064159324`):

```
test_missing_critical_span_drops_coverage_below_the_gate ... ok
test_prohibited_attributes_are_redacted_from_spans_logs_and_metrics ... ok
test_prohibited_metric_dimension_is_rejected ... ok
test_recorded_metric_value_comes_from_the_sdk_not_a_constant ... ok
test_required_metrics_export_without_run_or_user_id_dimensions ... ok
test_required_trace_tree_is_emitted_and_coverage_is_at_least_95_percent ... ok
test_run_id_dimension_is_rejected ... ok
test_v12_report_still_lists_the_required_spans_metrics_and_prohibitions ... ok
Ran 8 tests in 0.219s
OK
```

Implementation Control Plane, job `verify-control-plane` (job id `159064121787`):

```
Ran 28 tests in 0.429s
OK
Implementation control plane governance verification: PASS
```

## CI on PR #25 head `817ccef`

Foundation OpenTelemetry, job `otel-foundation` (job id `159066495733`):

```
test_identity_dimension_aliases_are_rejected ... ok
test_prohibited_attribute_aliases_are_redacted ... ok
test_prohibited_attributes_are_redacted_from_spans_logs_and_metrics ... ok
Ran 11 tests in 0.187s
OK
```

Implementation Control Plane, job `verify-control-plane` (job id `159066481686`):

```
Ran 28 tests in 0.433s
OK
Implementation control plane governance verification: PASS
```

CamelCase, nested, and suffixed-key redaction is local until the next CI run.

## Limits

- Coverage is measured on the required Foundation tree emitted by this package,
  not on a production load sample of every later service. Those services are
  not in this repository yet.
- Export in tests uses the SDK in-memory reader/exporter. No collector or
  dashboard is deployed.
- Attribute *values* are not scanned. A URL that embeds credentials in
  `http.url` is outside the v1.2 prohibited-attribute list.
- The matcher is a deny-list of v1.2 categories and derived aliases, not an
  allow-list of every span key.
- ADR-0015 is Proposed; the pin is recorded in `uv.lock` under ADR-0008's
  first-use rule.

## Gate status

| Gate | Status | Evidence |
|---|---|---|
| `FND-OTEL-G1` | PASS | tree emitter, coverage test, this file |
| `FND-OTEL-G2` | PASS | redaction module, alias/log tests, sabotage |
| `FND-OTEL-G3` | PASS | metrics module, identity-alias tests, sabotage |
