"""Verify the rendered Helm worker pools against the Temporal policy manifest.

`FND-DEPLOY-001`, `SRC-003`. Worker coverage was only *declared* in Python
(`worker.py`), so nothing showed a deployment polls each v1.2 queue with the
floor and scale policy v1.2 requires. This renders the real chart with `helm
template` and compares what Kubernetes would receive with
`docs/implementation/temporal-policy.json`, which shares no code with the chart.

Failure modes, each reproduced against this verifier by
tests/deploy/test_worker_pool_mutations.py:

* an enabled queue with no pool and no recorded deferral;
* a pool for a queue the manifest does not classify, or one that is disabled;
* a pool floor below `min_workers`;
* a queue forbidden to scale to zero given a floor of zero, or a ScaledObject
  that allows it;
* the scaler (HPA / KEDA) disagreeing with the manifest's scale policy;
* a pool whose container polls a different queue than its label says;
* the sandbox hard maximum departing from the recorded value, or a hard maximum on an HPA;
* a maximum below its floor, KEDA settings that depart from the manifest, a missing ADR-0013
  security control, or the v1.2 interactive-worker values (max 50, fallback, resources) altered.

It prints the open requirements and never claims `SRC-003` resolved.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path("docs/implementation/temporal-policy.json")
CHART = Path("infra/helm/continuum-workers")


def render(chart: Path, helm: str) -> list[dict[str, Any]]:
    proc = subprocess.run(
        [helm, "template", "verify", str(chart)], capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        raise ValueError(f"helm template failed: {proc.stderr.strip() or proc.stdout.strip()}")
    return [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]


def _polled_queue(deployment: dict[str, Any]) -> str | None:
    containers = deployment["spec"]["template"]["spec"]["containers"]
    for env in containers[0].get("env", []):
        if env.get("name") == "TEMPORAL_TASK_QUEUE":
            return str(env.get("value"))
    return None


def _security_errors(deployments: dict[str, dict[str, Any]]) -> list[str]:
    """ADR-0013 mandatory controls for ordinary workers, plus an explicit /tmp mount."""

    errors: list[str] = []
    for queue, dep in deployments.items():
        pod = dep["spec"]["template"]["spec"]
        container = pod["containers"][0]
        sec = container.get("securityContext", {})
        pod_sec = pod.get("securityContext", {})
        checks = {
            "runAsNonRoot": pod_sec.get("runAsNonRoot") is True,
            "allowPrivilegeEscalation=false": sec.get("allowPrivilegeEscalation") is False,
            "readOnlyRootFilesystem": sec.get("readOnlyRootFilesystem") is True,
            "capabilities drop ALL": sec.get("capabilities", {}).get("drop") == ["ALL"],
            "seccomp RuntimeDefault": pod_sec.get("seccompProfile", {}).get("type")
            == "RuntimeDefault",
        }
        errors.extend(
            f"{queue}: security control missing: {k}" for k, ok in checks.items() if not ok
        )
        mounts = {m["mountPath"] for m in container.get("volumeMounts", [])}
        if sec.get("readOnlyRootFilesystem") is True and "/tmp" not in mounts:
            errors.append(f"{queue}: read-only root filesystem without an explicit /tmp mount")
    return errors


def _keda_errors(name: str, spec: dict[str, Any], example: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    trigger = spec["triggers"][0]["metadata"]
    if trigger.get("queueTypes") != example["queue_types"]:
        errors.append(
            f"{name}: KEDA queueTypes is {trigger.get('queueTypes')!r}; "
            f"Activity worker pools need {example['queue_types']!r}"
        )
    if spec.get("pollingInterval") != example["polling_interval_seconds"]:
        errors.append(f"{name}: KEDA pollingInterval is {spec.get('pollingInterval')!r}")
    if spec.get("cooldownPeriod") != example["cooldown_period_seconds"]:
        errors.append(f"{name}: KEDA cooldownPeriod is {spec.get('cooldownPeriod')!r}")
    if trigger.get("targetQueueSize") != str(example["target_queue_size"]):
        errors.append(f"{name}: KEDA targetQueueSize is {trigger.get('targetQueueSize')!r}")
    return errors


def _interactive_errors(
    deployments: dict[str, dict[str, Any]],
    scalers: dict[str, dict[str, Any]],
    example: dict[str, Any],
) -> list[str]:
    """The values v1.2 states for the interactive worker, kept literally."""

    name = example["queue"]
    dep = deployments.get(name)
    if dep is None:
        return []
    errors: list[str] = []
    scaler = scalers.get(dep["metadata"]["name"], {}).get("spec", {})
    if scaler.get("maxReplicaCount") != example["max_replicas"]:
        errors.append(
            f"{name}: maximum {scaler.get('maxReplicaCount')!r} departs from v1.2's "
            f"{example['max_replicas']}"
        )
    trigger = (scaler.get("triggers") or [{}])[0].get("metadata", {})
    if trigger.get("activationTargetQueueSize") != str(example["activation_target_queue_size"]):
        errors.append(f"{name}: activationTargetQueueSize departs from v1.2")
    fb = example["fallback"]
    if scaler.get("fallback") != {
        "failureThreshold": fb["failure_threshold"],
        "replicas": fb["replicas"],
    }:
        errors.append(f"{name}: KEDA fallback departs from v1.2")
    resources = dep["spec"]["template"]["spec"]["containers"][0]["resources"]
    if resources != example["resources"]:
        errors.append(f"{name}: container resources depart from v1.2")
    return errors


def verify(root: Path, helm: str) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    manifest = json.loads((root / MANIFEST).read_text())
    chart = root / CHART
    values = yaml.safe_load((chart / "values.yaml").read_text())
    docs = render(chart, helm)

    deployments: dict[str, dict[str, Any]] = {}
    scalers: dict[str, dict[str, Any]] = {}
    for doc in docs:
        kind = doc["kind"]
        if kind == "Deployment":
            queue = _polled_queue(doc)
            label = doc["metadata"]["labels"].get("continuum.io/task-queue")
            if queue is None or queue != label:
                errors.append(
                    f"{doc['metadata']['name']}: polls {queue!r} but is labelled {label!r}"
                )
                continue
            if queue in deployments:
                errors.append(f"{queue}: more than one Deployment polls this queue")
            deployments[queue] = doc
        elif kind in ("HorizontalPodAutoscaler", "ScaledObject"):
            target = doc["spec"]["scaleTargetRef"]["name"]
            scalers[target] = doc

    errors.extend(_security_errors(deployments))
    example = manifest["v12_deployment_example"]
    deferred = {d["queue"]: d for d in values.get("deferredPools", [])}
    # A deferral is allowed only where the manifest itself records one: a queue whose
    # deployment disposition is "deferred", or one named by an open item. Anything else would
    # let a required pool be dropped by writing a reason.
    allowed_deferrals = {
        q["name"] for q in manifest["queues"] if q["deployment"]["disposition"] == "deferred"
    } | {item["queue"] for item in manifest.get("open_items", []) if "queue" in item}
    known: dict[str, dict[str, Any]] = {}
    for q in manifest["queues"]:
        known[q["name"]] = q
    for ext in manifest["extensions"]:
        if ext["classification"] == "approved_extension":
            known[ext["name"]] = {
                "name": ext["name"],
                "enabled": True,
                "min_workers": None,
                "scale_policy": None,
                "scale_to_zero_forbidden": False,
            }

    for name, q in known.items():
        if not q["enabled"]:
            if name in deployments:
                errors.append(f"{name}: disabled in the manifest but a pool is rendered")
            continue
        dep = deployments.get(name)
        if dep is None:
            note = deferred.get(name)
            if note is None or not str(note.get("reason", "")).strip():
                errors.append(f"{name}: enabled but has no pool and no reasoned deferral")
            elif name not in allowed_deferrals:
                errors.append(
                    f"{name}: deferral is not recorded in the manifest "
                    "(deferred disposition or open item)"
                )
            continue
        scaler = scalers.get(dep["metadata"]["name"])
        if scaler is None:
            errors.append(f"{name}: pool has no autoscaler")
            continue
        is_keda = scaler["kind"] == "ScaledObject"
        floor = scaler["spec"]["minReplicaCount" if is_keda else "minReplicas"]
        ceiling = scaler["spec"]["maxReplicaCount" if is_keda else "maxReplicas"]
        if ceiling < floor:
            errors.append(f"{name}: maximum {ceiling} is below the floor {floor}")
        if q.get("hard_maximum") is not None:
            if not is_keda:
                errors.append(f"{name}: a hard maximum needs a KEDA ScaledObject")
            if ceiling != q["hard_maximum"]:
                errors.append(
                    f"{name}: maximum {ceiling} departs from the recorded hard maximum "
                    f"{q['hard_maximum']}"
                )
        if is_keda:
            errors.extend(_keda_errors(name, scaler["spec"], example))
        policy = q["scale_policy"]
        if policy is not None and ("KEDA" in policy) != is_keda:
            errors.append(f"{name}: manifest policy {policy!r} but rendered {scaler['kind']}")
        if q["min_workers"] is not None and floor < q["min_workers"]:
            errors.append(f"{name}: floor {floor} is below v1.2 minimum {q['min_workers']}")
        if q["scale_to_zero_forbidden"] and floor < 1:
            errors.append(f"{name}: v1.2 forbids scale-to-zero but the floor is {floor}")

    errors.extend(_interactive_errors(deployments, scalers, example))
    for name in deployments:
        if name not in known:
            errors.append(f"{name}: pool for a queue the manifest does not classify")
    for name in deferred:
        if name in deployments:
            errors.append(f"{name}: listed as deferred but also rendered")

    open_items = [
        f"deferred: {n}: {' '.join(str(d['reason']).split())}" for n, d in deferred.items()
    ]
    open_items.append(
        "provisional values under ADR-0013 (Accepted): not load-validated, change only by a new ADR"
    )
    return errors, open_items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--helm", default=shutil.which("helm") or "helm")
    args = parser.parse_args(argv)
    try:
        errors, open_items = verify(args.root, args.helm)
    except (ValueError, OSError) as exc:
        print(f"worker pool verification could not run: {exc}", file=sys.stderr)
        return 2
    for err in errors:
        print(f"FAIL: {err}", file=sys.stderr)
    if errors:
        return 1
    print("Rendered worker pools match the Temporal manifest.")
    print("Open requirements (SRC-003 is NOT resolved by this check):")
    for item in open_items:
        print(f"  - {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
