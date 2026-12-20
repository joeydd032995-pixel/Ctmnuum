# Evidence — FND-DEPLOY-001 (partial; no gate is passed)

Work package: Helm, KEDA and autoscaling. Status stays `planned`: its dependency
`FND-INFRA-001` is `planned` (high risk, approval required) and there is no cluster. The
registry does not yet enforce package dependencies (audit finding T-02, WP-04), which is why this
work could start. It is recorded here rather than hidden.

## What exists

| Item | Where |
|---|---|
| Chart: one Deployment plus HPA or ScaledObject per pool | `infra/helm/continuum-workers/` |
| Verifier: renders the chart, compares to `temporal-policy.json` | `scripts/verify_worker_pools.py` |
| Mutation tests (9 values corruptions, 1 template corruption, + control) | `tests/unit/test_worker_pool_mutations.py` |
| CI job | `.github/workflows/foundation-deploy.yml` |
| Placeholders awaiting an ADR | `docs/adr/0013-worker-pool-placeholders-not-stated-by-v12.md` (Proposed) |

Pools rendered: control (HPA, floor 2), interactive (KEDA, floor 2), batch (KEDA, floor 0),
actions (HPA, floor 2, no zero), foundation (HPA, floor 1; ADR-0011 extension).
Not rendered: `continuum.gpu` (v1.2: disabled until configured). `continuum.sandbox` was not rendered in
the first version; see the ADR-0013 amendment section below.

## Verified by executing (local, Helm v3.18.4, kubeconform v0.7.0)

- `helm lint`: 0 charts failed. `helm template`: 10 resources.
- `python -m scripts.verify_worker_pools`: "Rendered worker pools match the Temporal manifest."
- `kubeconform -strict` with the datree CRD catalog for `ScaledObject`: "10 resources found in 1
  file - Valid: 10, Invalid: 0, Errors: 0, Skipped: 0".
- Kubeconform can fail: changing one `minReplicaCount` to a string gave "Valid: 9, Invalid: 1 ...
  got string, want integer".
- Mutation tests: 2 tests OK. Seven corruptions are each rejected for their own diagnostic.
- Sabotage: with the two floor checks in the verifier disabled, two mutation cases failed
  ("actions on KEDA with a floor of zero" for the wrong reason; "control floor below v1.2
  minimum" with exit 0). Restored, the suite passed again.
- `ruff check`, `ruff format --check`, `mypy .` (30 files): clean.

## Why no gate passes

| Gate | Status | Reason |
|---|---|---|
| `FND-DEPLOY-G1` | PENDING | `kubeconform` is schema validation, not Kubernetes **policy** validation (no Kyverno/OPA/kube-linter run). Not claimed. |
| `FND-DEPLOY-G2` | PENDING | The render shows scaler kind and floors. Nothing shows KEDA actually scaling a pool; that needs a cluster. `continuum.sandbox` is not rendered. |
| `FND-DEPLOY-G3` | PENDING | Rollback in staging needs a staging cluster. |

## What changes for SRC-003

`SRC-003` resolves "when FND-DEPLOY-001 shows rendered worker pools matching the manifest". Five of
six v1.2 queues now render and match, which closes part of `OPEN-WORKER-POOLS`. `SRC-003` stays
**open**: the sandbox pool is deferred (`OPEN-SANDBOX-MAX`), the maxima and thresholds are
placeholders pending ADR-0013, and nothing is applied to a cluster.

## Open

- `OPEN-SANDBOX-MAX`: owner to supply the hard maximum.
- ADR-0013: owner to accept, amend or reject the placeholders.
- No worker image exists; the chart's image is `registry.invalid/...` and cannot pull.

## Review findings fixed (Codex, head `b4d151d`)

| Finding | Verified how | Fix |
|---|---|---|
| P1: KEDA `queueTypes` defaults to `workflow`; these are Activity pools | KEDA temporal scaler docs: "`queueTypes` ... (Default: `workflow`)" | `queueTypes: "activity"` in the ScaledObject; verifier rejects anything else |
| P2: any reasoned deferral was accepted for an enabled queue | Reproduced by reading the branch; new mutation drops `continuum.interactive` behind a made-up reason | Deferral allowed only where the manifest records one (disposition `deferred` or an open item naming the queue) |
| P2: maximum below the floor passed | Kubernetes rejects `maxReplicas < minReplicas` | Verifier compares maximum to floor; new mutation `maxReplicas: 1` on control |

Sabotage: with the three new checks disabled, exactly those three cases failed; restored, the suite passed.

## ADR-0013 amendment applied (2026-12-20)

Owner accepted ADR-0013 with provisional values. Changes: sandbox pool renders with hard maximum 2
(KEDA, floor 0) and `OPEN-SANDBOX-MAX` moves to `closed_items`; the hard maximum is a field of
`TaskQueueSpec`, the manifest and the chart, cross-checked by both verifiers; foundation maximum 10;
KEDA polling 15 s and cooldown 60 s; mandatory security controls and an explicit `/tmp` mount are
asserted by the verifier; interactive keeps the values v1.2 states (maximum 50, activation 1,
fallback, resources). The first chart used 20 and default resources for interactive: a defect,
corrected here.

Sabotage: with the new worker-pool checks disabled, 7 mutation cases failed; restored, all passed.

Still open: `SRC-003` (nothing applied to a cluster), `FND-DEPLOY-G1`-`G3`, and the meaning of the
table's "CPU" and "Memory" pools (not applied). Gate statuses are unchanged.
