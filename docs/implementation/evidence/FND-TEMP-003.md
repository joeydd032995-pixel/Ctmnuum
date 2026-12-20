# Evidence — FND-TEMP-003

Work package: Temporal queue, priority and scaling reconciliation to v1.2
(audit findings F-06 and F-08; post-audit plan WP-01 + WP-02).

## Explicit reopening of FND-TEMP-001

`FND-TEMP-001` was `complete` with `FND-TEMP-G3` `PASS`. That acceptance was
misleading: the gate verified `services/orchestrator/temporal/policies.py`
against itself, and the policy module contained queues (`standard`, `background`,
`evaluation`, `mutation`) and priority keys (`production_action`, `background`,
`memory_distillation`) that appear nowhere in the v1.2 §7.1 reproduction, while
`continuum.gpu` and the intent of the six-queue table were not represented.
Reopened: `FND-TEMP-001` → `blocked`, `FND-TEMP-G3` → `PENDING`, `SRC-002` and
`SRC-003` open. Prior evidence is kept, not rewritten.

## What was done

| Area | Change | Source tag |
|---|---|---|
| Queues | Six v1.2 queues encoded as `TaskQueueSpec` (`V12_QUEUES`); `continuum.gpu` present but `enabled=False` | `[V12]` §7.1 |
| Invented queues | `standard`, `background`, `evaluation`, `mutation` removed. Measured first: referenced only by the tuple and one test; replay history references only `continuum.foundation` | removal |
| `continuum.foundation` | Kept as the single extension, `approved_extension` in the manifest; ADR-0011 **Accepted** 2026-12-20 by the owner | `[DECISION]` |
| Priority | Levels 1–5, 1 highest; names are `[DERIVED]`. Temporal SDK `Priority.priority_key` is also smaller-is-higher, so no adapter | `[V12]` levels |
| Fairness | Plan weights 2.0/1.5/1.0/0.5 encoded. Fairness key not implemented: base32 alphabet/case is unspecified | `[V12]` weights |
| Worker | `WorkerDeployment` now carries `scaling` and `deferred_queues`; `unresolved_scaling_requirements()` reports the sandbox hard maximum as an open requirement | `[DERIVED]` |
| Manifest | `docs/implementation/temporal-policy.json`, authored independently of the code | — |
| Verifier | `scripts/verify_temporal_policy.py` cross-checks manifest ↔ §7.1 reproduction ↔ code | — |

## F-08 re-measurement (worker deployment queue coverage)

Before: worker deployment polled the invented queue list; v1.2 queues
`control`, `interactive`, `batch`, `actions`, `sandbox` had no coverage assertion
and `gpu` had no recorded deferral. After: every enabled v1.2 queue is covered
or the verifier fails; `continuum.gpu` is deferred with the v1.2 reason; coverage
is asserted in `tests/temporal/test_temporal_policy_v12.py` and by the verifier.

**Limit, stated plainly:** coverage is *declarative*. There are no per-queue worker
pools and `infra/` is empty, so nothing proves a worker actually polls each
queue in a running system. `SRC-003` therefore stays open.

## Mutation evidence (tests that can fail)

`tests/temporal/test_temporal_policy_mutations.py` copies the inputs to a temp
tree, applies one corruption, runs the real verifier in a subprocess and requires
a non-zero exit **and** the specific diagnostic. 17 mutations, including: remove a
queue from code; remove it from the manifest; reintroduce an invented queue;
make `actions` scale-to-zero; flip priority direction; change a fairness weight;
mark `continuum.foundation` accepted without ADR acceptance; drop deployment
coverage; hide the unresolved sandbox maximum. An unmutated copy is asserted to
pass (control) and originals are digest-checked unchanged.

Sabotage check: disabling two verifier checks made exactly three mutation cases
fail, one of them "rejected for the wrong reason". The verifier was restored and
the suite re-run green.

Control-plane tests added in `tests/control_plane/test_control_plane.py`: restoring
`complete` on `FND-TEMP-001` while `SRC-002` is open fails; `FND-TEMP-002`
`complete` with a reopened dependency fails; `FND-TEMP-003` `complete` with
pending hard gates fails; an unmutated copy passes.

## Not done / open

- `OPEN-SANDBOX-MAX`: v1.2 requires a hard maximum for `continuum.sandbox` and
  gives no number. Not invented. Owner `FND-DEPLOY-001`.
- `OPEN-FAIRNESS-KEY`: key derivation (base32 case) unspecified; unassigned.
- `OPEN-WORKER-POOLS`: real per-queue worker pools; owner `FND-DEPLOY-001`.
- Five Temporal server-dependent tests could not run in the review sandbox
  (`temporal.download` blocked). They are **not** claimed as passing; `FND-TEMP3-G6`
  requires them in CI.
- ADR-0011 was **Accepted** on 2026-12-20 by the repository owner's direct instruction
  (`FND-TEMP3-G5` PASS). `FND-TEMP3-G6` is still PENDING: it needs the 5
  server-dependent tests executed (CI) and fresh G3 evidence, so `SRC-002`/`SRC-003`
  stay open and the package stays `in_progress`.

## FND-TEMP3-G6 progress — server-dependent tests executed in CI (2026-12-20)

Source: GitHub Actions run `50598754601` ("Temporal Foundation"), job `temporal-contracts`
(job id `156128790199`), head `e2234c9` on PR #16. The Temporal code under test is
unchanged from `main` at `0dac0ce`; PR #16 changes only ADR/registry/evidence text.
Log lines quoted verbatim from the job log:

```
Temporal policy matches the manifest and the v1.2 section 7.1 reproduction.
test_foundation_workflow_executes_through_temporal_worker (test_temporal_execution.TemporalExecutionTests...) ... ok
test_invalid_request_fails_execution_without_workflow_task_retry_loop (test_temporal_execution.TemporalExecutionTests...) ... ok
test_current_history_records_patch_marker_and_replays (test_temporal_replay.TemporalReplayTests...) ... ok
test_current_workflow_replays_pre_patch_history (test_temporal_replay.TemporalReplayTests...) ... ok
test_versioned_worker_covers_and_executes_foundation_queue (test_worker_versioning.WorkerVersioningTests...) ... ok
Ran 44 tests in 5.630s
OK
```

The five tests above are the ones that start `WorkflowEnvironment.start_time_skipping()`
(a real Temporal test server) and could not run in the review sandbox. The log contains no
`skipped` marker. The same job also ran the 17-mutation verifier test
(`test_every_mutation_is_rejected_for_its_own_reason ... ok`).

**What this closes of G6:** the clause "the full Temporal suite including the server-dependent
tests has executed against it".

**What it does not close — `FND-TEMP3-G6` stays `PENDING`:**

- `FND-TEMP-G3` has not been re-passed. It needs its own fresh evidence entry in
  `FND-TEMP-001`/`FND-TEMP-002`; this section is evidence for it, not the re-pass.
- `SRC-003` is not resolved: worker coverage is still declarative, there are no rendered
  per-queue worker pools and `infra/` is empty (`OPEN-WORKER-POOLS`, `FND-DEPLOY-001`).
  A green run of tests that execute one worker on `continuum.foundation` does not show
  that workers poll the five other queues.
- `SRC-002` is not yet resolved in the registry; whether ADR-0011 plus this run suffices
  is the owner's call on the gap's own wording.
