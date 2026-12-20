# ADR-0011: The `continuum.foundation` queue extension, and reconciliation of the Temporal queues to v1.2

- **Status:** Accepted
- **Accepted:** 2026-12-20, by the repository owner, who instructed acceptance directly in the review session ("Accept it and start WP-03") after reading this ADR. Claude drafted it and did not accept it.
- **Date:** 2026-12-20
- **Related:** `FND-TEMP-003`; source gaps `SRC-002` (F-06) and `SRC-003` (F-08); issues #13 and #14; `CONT-V12-TEMP-001`; `CONT-LOCAL-GOV-001`
- **Closes:** nothing by itself. Acceptance satisfies `FND-TEMP3-G5`. `SRC-002` and `SRC-003` stay open until `FND-TEMP3-G6` (fresh G3 evidence including the server-dependent Temporal tests) passes.

## Context

`FND-TEMP-001` was marked complete with `FND-TEMP-G3` ("task queues … are encoded
and tested") PASS while `policies.py` carried seven task queues, of which v1.2
names six and only two matched, and a priority scale that ran in the opposite
direction to v1.2's. The traceability audit (T-01) found it; issues #13 and #14
recorded it. This ADR records what the reconciliation did and the one thing it
cannot decide.

## What needs no decision

These follow from v1.2 and are encoded as `[V12]`, not decided:

- the six queues, their minimum workers and scale policies (§7.1);
- `continuum.actions` may not scale to zero; `continuum.sandbox` needs a hard maximum;
- priority 1 (highest) to 5, with v1.2's five meanings;
- the four fairness plan weights;
- `continuum.gpu` is "Disabled until configured", so its absence from the
  deployment is v1.2's own deferral.

Temporal's `Priority.priority_key` is also "smaller integers correspond to higher
priorities" with a default maximum of 5, so no adapter is applied at that
boundary. That is asserted by a test, not assumed.

## Removed: four queues with no source

`continuum.standard`, `continuum.background`, `continuum.evaluation` and
`continuum.mutation` were invented. Before removing them, every reference in the
tree was measured: each appeared only in the `TASK_QUEUES` tuple and one
assertion. No workflow, activity, replay history or deployment routed to them.
Removal restores v1.2; it is not a new decision, so it is recorded here rather
than decided here. The priority keys `production_action`, `background` and
`memory_distillation` were removed on the same reasoning.

## Decision requested: keep `continuum.foundation` as an extension

v1.2 does not name it. The Foundation workflow (`continuum.foundation.workflow`),
its recorded replay history under `tests/temporal/history/`, and every Temporal
execution and versioning test run on it. Removing it would invalidate recorded
histories, which is a larger and separately reviewable change.

**Proposal:** keep `continuum.foundation` as an explicit Foundation-phase
extension, classified `awaiting_decision` in `docs/implementation/temporal-policy.json`,
not described as v1.2 behaviour. Its retirement — moving the Foundation workflow
onto a v1.2 queue and regenerating its history — is a separate package, and is
deliberately not bundled into this one.

**Effect of acceptance:** `continuum.foundation` is an approved extension, still
not presented as v1.2 behaviour. `FND-TEMP3-G5` passes. `SRC-002` remains open
until `FND-TEMP-001` re-passes `FND-TEMP-G3` with new evidence.

## Values v1.2 states no number for

These are not decided here and are not encoded:

- **`continuum.sandbox` hard maximum.** v1.2 requires one and gives no value. The
  deployment reports it as an unresolved requirement; `FND-DEPLOY-001` owns the
  number, which will need its own ADR.
- **The fairness key.** `w:<base32(sha256(workspace_id))[0:26]>` leaves the case of
  the base32 text unspecified, and fair scheduling is not a Foundation
  deliverable. Deferred, with no owning package yet.

## Consequences

- `CONT-LOCAL-GOV-001` now has a Python-side defence: an undocumented queue fails
  `scripts/verify_temporal_policy.py` whether or not anyone tagged it.
- Declaring coverage is not proof that workers poll a queue. No per-queue worker
  pool exists and `infra/` is empty; that is `OPEN-WORKER-POOLS` in the manifest.
- Retiring `continuum.foundation` later needs a new ADR superseding this one and a
  package that regenerates the recorded histories.
