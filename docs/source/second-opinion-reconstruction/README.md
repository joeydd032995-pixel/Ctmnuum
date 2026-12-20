# Second-opinion reconstruction (NOT the missing v1.2 artifact)

These files were uploaded as the "Continuum v1.2 Core Implementation Artifact". They are
**not** the original machine-readable artifact the v1.2 report links to (SRC-001 stays open).
Their own README says they were "reconstructed from the uploaded … PDF", and their YAML says
that apart from the `memory_embeddings` contract and the event field list the columns,
constraints and indexes are "implementation proposals".

Treat as an independent reading of the same PDF, useful for comparison. Nothing in
`docs/spec/` is tagged `[V12]` or `[V11]` on the strength of these files, and none may be
(CONT-LOCAL-GOV-001).

Known defect: `core_schema.sql` does not apply on PostgreSQL 18.6 as uploaded. `evaluation_results`
has a composite FK to `evaluations(workspace_id, id)` but `evaluations` has no matching unique
constraint; the script is one transaction, so nothing is created. Adding
`UNIQUE (workspace_id, id)` to `evaluations` is enough for it to apply (verified; the files here
are unmodified).

Comparison: `docs/implementation/audits/2026-12-20-second-opinion-diff/README.md`.

SHA-256 of the files in this directory (the zip contains the same four files; its
`core_schema.sql` is byte-identical to the loose one):

```
8036b58d050b223ec3b5068193cf97d915087f5bd5188428fe78e6e344423950  Continuum_v1.2_Core_Implementation_Artifact.zip
5f4a2718ff2e1680b73fd002540158dc91eb5bc4f6ca831609e6a054d9b0be32  continuum_v1_2_core.yaml
cea9f8c8dff8a8909e1953cdde4c115dfae8011a9d6ca5c5e08913139176fcda  core_schema.sql
256609f309c5c09234dfb31a52cfa1bf43db10f0efeeac4c9eea668ff3b8bd30  upstream-README.md
```
