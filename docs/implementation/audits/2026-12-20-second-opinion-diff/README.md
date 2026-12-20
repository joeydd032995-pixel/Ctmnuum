# Second-opinion schema vs `docs/spec` derived schema

Scope: table-by-table comparison of `docs/source/second-opinion-reconstruction/core_schema.sql`
(**A**) and `docs/spec/continuum_v1.2_core_schema.derived.sql` (**B**), each applied to a fresh
PostgreSQL 18.6 + pgvector 0.8.6 database, read back from the catalog. Reproduce with
`compare.py` (needs two scratch databases). Full per-table output: `columns.md`.

A needed one patch to apply (see the source README). Both are reconstructions of a PDF that
supplies DDL for only `memory_embeddings` and the `events` field list, so a difference is a
difference between two proposals, not evidence either is wrong about v1.2.

## Where the two agree on the source-defined parts

- `memory_embeddings`: identical columns, types and nullability. HNSW `m=16`, `ef_construction=64`,
  `vector(512)` in both.
- `events`: A has exactly the 17 contract fields. B has the same 17 plus `hash_version`,
  `payload_artifact_id`, `sequence` (B's additions; `actor_id` is `uuid` in B and `text` in A,
  `trace_id` is fixed-length in B and `text` in A).
- Same 25 table names. B additionally has `event_schemas` and the view `artifacts_due_for_expiry`.

## Everything else differs

Every other table differs in columns (see `columns.md`); e.g. `runs` A `goal/reasoning_depth/...` vs B
`objective/depth/token_budget/...`; `mutations` A `mutation_type/rationale/...` vs B `class/hypothesis/...`.
These are two independent guesses and the divergence itself is information: where the guesses
disagree, the PDF clearly did not pin the column down.

## ADR-0006 second look: `models` and the shared catalogue

- A keeps `models.workspace_id` nullable and its policy is
  `workspace_id IS NULL OR workspace_id = current_workspace_id()`: a shared global catalogue
  visible to every tenant, plus per-tenant rows.
- B has no `workspace_id` on `models` (non-tenant table, listed as such in the tenant inventory).
- ADR-0006 removed the `OR workspace_id IS NULL` disjunct; the tenant-isolation mutation
  "legacy `OR workspace_id IS NULL` disjunct" guards it. A is the shape that mutation forbids.
- What this shows: an independent reading of the PDF also arrived at a shared model catalogue.
  That is support for the question "did ADR-0006 drop something v1.2 intended", but it is not
  source text and does not overturn the ADR. To decide, check the report/PDF wording on whether
  built-in models/agents are global; that is the evidence to cite, not A.

## Deletion behaviour (corrects an earlier statement)

- Foreign keys declared with `ON DELETE CASCADE`: A 31 of 58, B 31 of 48. Equal counts, so cascade
  use alone does not separate them.
- On `events`: A has a cascading FK from `events` to `workspaces` and an FK on `causation_event_id`.
  B has neither (ADR-0003: no deletion of domain rows). An earlier remark of mine blamed "the
  report" for cascading; the accurate statement is that this second opinion cascades the
  append-only event store from `workspaces` and B does not.

## Limits

Catalog comparison only: no constraints/CHECK/index/trigger-level diff, no behavioural test of A's
policies, and A's `users` self-policy vs B's was not compared. A column difference is not a bug.
