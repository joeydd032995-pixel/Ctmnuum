# Evidence — FND-OTEL-001

Work package: OpenTelemetry and dashboard foundation.

This slice does not touch `FND-DB-001`, `FND-CICD-001`, or `FND-TEMP3-G6`.

## What exists

| Item | Where |
|---|---|
| Required trace tree emitter and coverage | `packages/continuum_telemetry/tracing.py` |
| Prohibited-attribute redaction | `packages/continuum_telemetry/redaction.py` |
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

## GREEN

```
python -m unittest tests.unit.test_otel_foundation -v
Ran 6 tests ... OK
```

- Required tree emitted: all 17 `[V12]` span names present; coverage `1.0` ≥ `0.95`.
- Dropping `continuum.run` drops coverage below `0.95`.
- Prohibited attributes are stripped; `continuum.workspace_id` is kept.
- All 16 required metrics export through the OpenTelemetry SDK; `run_id` / `user_id` are absent from dimensions.
- `record_metric(..., dimensions={"run_id": "run-1"})` raises `MetricDimensionError`.
- `record_metric(..., dimensions={"raw_prompts": "..."})` raises `MetricDimensionError`.
- `record_metric("continuum_runs_total", 7)` reads `7.0` back from the SDK, not a hard-coded `1.0`.

## Sabotage

`is_prohibited` was forced to return `False`. The redaction test failed with
`'raw prompts' unexpectedly found`. The check was restored and the suite passed.

## CI on PR #25 head `9e9efe5`

Implementation Control Plane, job `verify-control-plane` (job id `159059517140`):

```
Ran 28 tests in 0.219s
OK
Implementation control plane governance verification: PASS
```

Quality job `159059126146`:

```
Every [DECISION] is covered by an accepted ADR, and the enumeration agrees.
36 files already formatted
All checks passed!
Success: no issues found in 36 source files
```

The OpenTelemetry unit tests were not in that first CI set. `.github/workflows/foundation-otel.yml` now runs them after quality so the gate evidence is not only local.

## CI on PR #25 head `3c84065`

Foundation OpenTelemetry, job `otel-foundation` (job id `159060598180`):

```
test_missing_critical_span_drops_coverage_below_the_gate ... ok
test_prohibited_attributes_are_redacted_from_spans_logs_and_metrics ... ok
test_required_metrics_export_without_run_or_user_id_dimensions ... ok
test_required_trace_tree_is_emitted_and_coverage_is_at_least_95_percent ... ok
test_run_id_dimension_is_rejected ... ok
test_v12_report_still_lists_the_required_spans_metrics_and_prohibitions ... ok
Ran 6 tests in 0.139s
OK
```

Implementation Control Plane, job `verify-control-plane` (job id `159060601670`):

```
Implementation control plane governance verification: PASS
```

## Limits

- Coverage is measured on the required Foundation tree emitted by this package,
  not on a production load sample of every later service.
- No collector or dashboard is deployed.
- ADR-0015 is Proposed; the pin is recorded in `uv.lock` under ADR-0008's
  first-use rule.

## Gate status

| Gate | Status | Evidence |
|---|---|---|
| `FND-OTEL-G1` | PASS | tree emitter, coverage test, this file |
| `FND-OTEL-G2` | PASS | redaction module, redaction test, sabotage |
| `FND-OTEL-G3` | PASS | metrics module, dimension tests |
