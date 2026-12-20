# ADR-0013: Provisional Kubernetes capacity and security defaults for values v1.2 does not state

- **Status:** Accepted (with provisional operating values)
- **Accepted:** 2026-12-20, by the repository owner, who wrote the amendment below and instructed that `OPEN-SANDBOX-MAX` be closed once the maximum is recorded. Claude drafted the original Proposed text and applied the amendment; Claude did not accept it.
- **Date:** 2026-12-20
- **Related:** `FND-DEPLOY-001`; `SRC-003`; `OPEN-SANDBOX-MAX`, `OPEN-WORKER-POOLS`; ADR-0011; ADR-0012; `CONT-LOCAL-GOV-001`

## Context

v1.2 section 7.1 fixes, per queue, the minimum workers and the scale policy and requires a hard
maximum for `continuum.sandbox` without giving a number. A Helm chart cannot render an HPA or a
ScaledObject without a maximum, a trigger threshold, resource requests and a security context.
The v1.2 report states some of these only for the interactive worker and the gateway.

## Decision (owner amendment, verbatim)

> **ADR-0013 Amendment — Provisional Kubernetes Capacity and Security Defaults**
>
> **Status:** Accepted with provisional operating values.
>
> The following values are approved as initial configuration defaults for Continuum's Kubernetes
> deployment. They are not load-validated capacity guarantees. They remain subject to revision
> through a subsequent ADR supported by measured workload, resource, latency, reliability, and
> cost evidence.
>
> **Replica limits**
>
> | Pool | Minimum | Maximum |
> |---|---|---|
> | Foundation / system | 1 | 10 |
> | CPU | 0 | 20 |
> | Memory | 0 | 20 |
> | Actions | 2 | 10 |
> | Sandbox | 0 | 2 |
>
> The foundation minimum applies to the foundation pool and does not override the independent
> Temporal queue minimums defined in v1.2. GPU remains disabled and deferred until explicitly
> configured.
>
> **Autoscaling:** HPA CPU utilization target 70%. KEDA Temporal queue target 5 tasks. KEDA polling
> interval 15 seconds. KEDA cooldown period 60 seconds. Sandbox minimum replicas 0, maximum 2. The
> queue target is an initial common default; per-queue tuning may be introduced when workload
> measurements justify it.
>
> **Container resources:** The gateway and interactive worker retain the CPU and memory requests
> and limits explicitly specified in v1.2. The additional foundation, CPU, memory, actions, and
> sandbox resource profiles are provisional implementation defaults. They must be benchmarked
> before production capacity is considered validated.
>
> **Security:** Mandatory for ordinary application and worker containers: non-root execution;
> privilege escalation disabled; read-only root filesystem; all Linux capabilities dropped;
> RuntimeDefault seccomp profile. Required temporary writable storage must be explicitly mounted.
> Sandbox isolation remains a separate security requirement and cannot be satisfied by container
> resource limits or security context alone.
>
> **Evidence and review requirements:** The approved values do not establish production capacity
> or close cluster-deployment acceptance gates. Reassessment must use: per-pool CPU and memory
> utilization; queue depth and queue age; worker saturation and poller availability; scaling
> response and stabilization behavior; task completion latency and failure rates; sandbox
> concurrency, execution duration, and resource consumption; cost per completed workload; load and
> failure-recovery tests. A subsequent ADR is required to change these approved values.
>
> `OPEN-SANDBOX-MAX` may be closed after the maximum of 2 is recorded in the authoritative
> registry, chart configuration, verifier, and tests. `SRC-003` remains open until the required
> cluster-level implementation evidence exists. `FND-DEPLOY-G2` remains subject to its full
> deployment and verification requirements.

## How it was applied (Claude's note, not owner text)

- **Sandbox maximum 2** is recorded in `docs/implementation/temporal-policy.json` (`hard_maximum`),
  `services/orchestrator/temporal/policies.py`, `infra/helm/continuum-workers`, and checked by
  `scripts/verify_temporal_policy.py`, `scripts/verify_worker_pools.py` and their tests.
  `OPEN-SANDBOX-MAX` moved to `closed_items`. The sandbox pool now renders.
- Foundation 1-10, actions 2-10, KEDA polling 15 s, cooldown 60 s, target 5, HPA 70%, the security
  controls and an explicit `/tmp` mount are in the chart and verified.
- **Pool names:** the table's "CPU" and "Memory" pools do not correspond to any v1.2 queue
  (control, interactive, batch, actions, sandbox, gpu) or the foundation extension. They are
  **not applied**. Control and batch keep their earlier placeholder maxima (10, 20).
- **Interactive:** the table has no row. v1.2 states interactive-worker values (maximum 50,
  activation 1, fallback 3/4, resources 500m/1Gi requests and 4/4Gi limits); the chart now uses
  them. The earlier chart used 20 and default resources for interactive, which departed from v1.2;
  that was a defect in the first version of this chart, not a decision.
- The gateway is not in this chart.

Provisional means provisional: none of this is a capacity claim. No gate changes status.

## Follow-up amendment — Proposed, NOT accepted

The repository owner supplied a second text, headed "Proposed amendment for acceptance"
("Kubernetes Resource Pools and Temporal Worker Scaling Limits"). It has not been accepted; no one
has said so. This section records what it says and what changes if it is accepted. Claude does not
accept ADRs.

- **CPU and Memory are Kubernetes node pools, not Temporal queues.** A queue name is not a node
  pool; the same queue may run on either. This resolves the "not applied" point above: nothing is
  missing from the queue table.
- **Maxima stated outright:** control 10, interactive 50, batch 20, actions 10, sandbox 2, gpu
  disabled. These equal the values already in the chart, manifest and code, so **no value changes**.
- Autoscaling, security baseline and the gateway/interactive resource examples restate the
  Accepted amendment above.
- **New evidence requirements (not met):** node pools defined independently of queue limits;
  scheduling and requests verified against them; scale-up/down and scale-to-zero tested; recovery
  and Schedule-to-Start latency recorded. `SRC-003` and `FND-DEPLOY-G2` stay open.
- **Not implemented:** the chart sets no `nodeSelector`, tolerations or node-pool affinity, because
  no node pool is defined anywhere in this repository. Adding scheduling would invent pool names.
