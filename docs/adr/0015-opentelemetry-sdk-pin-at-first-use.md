# ADR-0015: OpenTelemetry SDK pinned at first use

- **Status:** Proposed
- **Date:** 2026-12-24
- **Related:** `FND-OTEL-001`; ADR-0008; `CONT-LOCAL-GOV-001`

## Context

v1.2 requires OpenTelemetry as the common telemetry layer and does not state an
SDK version. ADR-0008 requires `opentelemetry-*` to be pinned by the package
that first uses it and recorded in `uv.lock`.

## Decision

`FND-OTEL-001` pins `opentelemetry-api==1.46.2` and `opentelemetry-sdk==1.46.2`.
These versions are implementation pins, not recovered v1.2 text. This ADR does
not accept itself.

## Consequences

A later package that needs a different OpenTelemetry line must change the pin
in `pyproject.toml` and `uv.lock` together.
