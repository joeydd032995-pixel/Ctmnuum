# ADR-0013: Worker pool values that v1.2 does not state

- **Status:** Proposed
- **Date:** 2026-12-20
- **Related:** `FND-DEPLOY-001`; `SRC-003`; `OPEN-SANDBOX-MAX`, `OPEN-WORKER-POOLS`; ADR-0011; `CONT-LOCAL-GOV-001`
- **Requested by:** the repository owner chose `FND-DEPLOY-001` as the next package. Claude drafted this and did not accept it.

## Context

v1.2 section 7.1 fixes, per queue, the minimum workers and the scale policy (HPA or KEDA,
scale-to-zero or not) and requires a hard maximum for `continuum.sandbox` without giving a number.
A Helm chart cannot render an HPA or a ScaledObject without a maximum, a trigger threshold,
resource requests and a security context. None of those are in v1.2.

## Decision (proposed)

The chart in `infra/helm/continuum-workers/` carries the following as **placeholders tagged
`[DECISION]`**, not as v1.2 behaviour:

| Value | Placeholder |
|---|---|
| `maxReplicas`: control / interactive / batch / actions / foundation | 10 / 20 / 20 / 10 / 2 |
| `continuum.foundation` floor | 1 |
| HPA CPU target | 70% |
| KEDA `targetQueueSize` | 5 |
| Container resources | requests 250m / 256Mi; limits 1 / 512Mi |
| Security context | non-root, no privilege escalation, read-only root filesystem, seccomp RuntimeDefault |

`continuum.sandbox` is **not rendered**: its hard maximum is `OPEN-SANDBOX-MAX` and is not invented.
`continuum.gpu` is not rendered: v1.2 disables it until configured.

Accepting this ADR approves the placeholders as a starting point only. It does not set capacity
and does not resolve `OPEN-SANDBOX-MAX`.

## Consequences

- `SRC-003` stays open until the sandbox pool renders with an owner-supplied maximum and the
  pools are applied to a cluster.
- Real capacity numbers need load evidence, which does not exist yet.
