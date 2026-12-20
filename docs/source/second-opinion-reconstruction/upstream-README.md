# Continuum v1.2 Core Implementation Artifact

This bundle is a standalone, machine-readable implementation artifact reconstructed from the
uploaded **Continuum v1.2 Implementation Specification and Phase-Gated Execution Plan.pdf**.

## Contents

- `continuum_v1_2_core.yaml` — machine-readable architecture, table inventory, dependency baseline,
  event contract, Temporal definitions, embedding/retrieval settings, artifact, tool, sandbox and
  observability contracts.
- `core_schema.sql` — PostgreSQL 18 DDL for all 25 named tables, indexes, RLS policies and core
  constraints.

## Important source-fidelity distinction

The v1.2 PDF names 25 core tables. It provides detailed SQL DDL for `memory_embeddings` and a
field-level contract for `events`, but does not include complete DDL for the other named tables.
This artifact supplies proposed implementation DDL for the remaining tables. These proposals are
explicitly marked as such in the YAML. They are not represented as verbatim source text.

## Table coverage

- [x] `continuum.users`
- [x] `continuum.workspaces`
- [x] `continuum.workspace_members`
- [x] `continuum.runs`
- [x] `continuum.artifacts`
- [x] `continuum.agents`
- [x] `continuum.models`
- [x] `continuum.agent_versions`
- [x] `continuum.model_metrics`
- [x] `continuum.evidence`
- [x] `continuum.claims`
- [x] `continuum.claim_evidence`
- [x] `continuum.memories`
- [x] `continuum.memory_embeddings`
- [x] `continuum.memory_edges`
- [x] `continuum.failures`
- [x] `continuum.tools`
- [x] `continuum.tool_versions`
- [x] `continuum.tool_executions`
- [x] `continuum.evaluations`
- [x] `continuum.evaluation_results`
- [x] `continuum.mutations`
- [x] `continuum.mutation_evaluations`
- [x] `continuum.events`
- [x] `continuum.cost_events`

**Coverage: 25/25 named tables have CREATE TABLE statements.**

## Apply

Review the proposed schema and role model first. The script assumes permission to create the
`vector` extension and schema. Run it with a migration role, not the application runtime role.
The runtime role must not have `BYPASSRLS`. Configure grants separately for your deployment.

Every tenant-scoped application transaction must set context transaction-locally:

```sql
BEGIN;
SET LOCAL app.workspace_id = '<workspace UUID>';
SET LOCAL app.user_id = '<user UUID>';
-- tenant-scoped operations
COMMIT;
```

Large content over 256 KiB belongs in S3; store only metadata, object reference and SHA-256 in
PostgreSQL. Event hash canonicalization/preimage must be fixed in the event writer before production.

## Validation performed

- YAML parsed and round-tripped successfully.
- Exactly 25 unique `CREATE TABLE continuum.<name>` statements found.
- Generated table names match the v1.2 table inventory exactly.
- SQL has not been executed against a live PostgreSQL 18/Neon database in this generation step.
