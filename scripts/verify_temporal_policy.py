"""Verify the Temporal queue, priority, scaling and deployment policy against v1.2.

`CONT-V12-TEMP-001`. A declared policy is not an enforced one: F-06 existed
because `policies.py` carried seven queues and an inverted priority scale while
a gate read PASS. This verifier compares three things that must agree and share
no code:

1. `docs/implementation/temporal-policy.json`, authored with literal values;
2. the `[V12]` reproduction of v1.2 section 7.1 in the derived artifact, parsed
   rather than imported, so the manifest cannot be edited to match the code
   without also editing the reproduction of the source;
3. the implementation: `policies.py` and the worker deployment.

Failure modes, each reproduced by tests/temporal/test_temporal_policy_mutations.py
against this real verifier rather than a helper:

* a v1.2 queue missing from, or altered in, the code;
* a queue in the code that no manifest entry classifies (undocumented);
* a queue the manifest says was removed, present again;
* an inverted or altered priority scale, or altered fairness weights;
* a required queue neither covered by the deployment nor explicitly deferred;
* an extension awaiting a decision, or an approved one whose ADR is not Accepted;
* a manifest that disagrees with the reproduction of v1.2 section 7.1.
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path("docs/implementation/temporal-policy.json")
COMPANION = Path("docs/spec/Continuum_v1.2_Core_Implementation_Artifact.derived.md")

QUEUE_KEYS = (
    "name",
    "responsibility",
    "min_workers",
    "scale_policy",
    "scale_to_zero_forbidden",
    "hard_maximum_required",
    "hard_maximum",
    "enabled",
    "provenance",
    "deployment",
)
EXTENSION_CLASSIFICATIONS = {"approved_extension", "awaiting_decision", "removed"}

# | `continuum.control` | Workflow coordination | 2 | HPA / Worker Controller |
QUEUE_ROW = re.compile(r"^\|\s*`(continuum\.\w+)`\s*\|([^|]*)\|\s*(\d+)\s*\|([^|]*)\|\s*$", re.M)
PRIORITY_ROW = re.compile(r"^([1-5])\s*=\s*(.+)$", re.M)
FAIRNESS_WEIGHT = re.compile(r"([a-z]+/[a-z]+|free)\s+(\d+\.\d+)")


def _load_manifest(root: Path) -> tuple[dict[str, Any] | None, list[str]]:
    path = root / MANIFEST
    if not path.is_file():
        return None, [f"{MANIFEST}: manifest is missing"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return None, [f"{MANIFEST}: not valid JSON ({exc})"]
    if not isinstance(data, dict):
        return None, [f"{MANIFEST}: expected an object"]
    errors: list[str] = []
    for key in ("queues", "extensions", "priority", "fairness", "open_items"):
        if key not in data:
            errors.append(f"{MANIFEST}: missing required key '{key}'")
    return (None if errors else data), errors


def _manifest_shape_errors(manifest: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    names: set[str] = set()
    for entry in manifest["queues"]:
        for key in QUEUE_KEYS:
            if key not in entry:
                errors.append(f"manifest queue {entry.get('name')!r}: missing '{key}'")
        name = entry.get("name")
        if name in names:
            errors.append(f"manifest queue {name!r} appears twice")
        names.add(str(name))
        deployment = entry.get("deployment", {})
        if deployment.get("disposition") not in {"covered", "deferred"}:
            errors.append(
                f"manifest queue {name!r}: deployment.disposition must be covered/deferred"
            )
        if deployment.get("disposition") == "deferred" and not deployment.get("basis"):
            errors.append(f"manifest queue {name!r}: a deferral must state its basis")
    for entry in manifest["extensions"]:
        name = entry.get("name")
        if name in names:
            errors.append(f"manifest: {name!r} is both a v1.2 queue and an extension")
        names.add(str(name))
        classification = entry.get("classification")
        if classification not in EXTENSION_CLASSIFICATIONS:
            errors.append(f"manifest extension {name!r}: unknown classification {classification!r}")
        if not entry.get("reason"):
            errors.append(f"manifest extension {name!r}: a classification must state its reason")
        if classification in {"approved_extension", "awaiting_decision"} and not entry.get(
            "decision"
        ):
            errors.append(f"manifest extension {name!r}: {classification} must cite an ADR")
    for entry in manifest["queues"]:
        if entry["hard_maximum_required"] and not isinstance(entry["hard_maximum"], int):
            errors.append(f"manifest queue {entry['name']}: a required hard maximum has no value")
        if not entry["hard_maximum_required"] and entry["hard_maximum"] is not None:
            errors.append(
                f"manifest queue {entry['name']}: carries a maximum v1.2 does not require"
            )
    for item in manifest["open_items"]:
        for key in ("id", "statement", "owner", "acceptance"):
            if not item.get(key):
                errors.append(f"manifest open item {item.get('id')!r}: missing '{key}'")
    return errors


def _reproduction_errors(manifest: dict[str, Any], root: Path) -> list[str]:
    """Cross-check the manifest against the [V12] reproduction of section 7.1."""

    path = root / COMPANION
    if not path.is_file():
        return [f"{COMPANION}: the reproduction of v1.2 section 7.1 is missing"]
    text = path.read_text(encoding="utf-8")
    start = text.find("### 7.1 Stated in v1.2")
    end = text.find("**Workflow catalog**", start)
    if start < 0 or end < 0:
        return [f"{COMPANION}: cannot locate section 7.1; refusing to skip the cross-check"]
    section = text[start:end]
    errors: list[str] = []

    rows = {
        m.group(1): (int(m.group(3)), m.group(4).replace("*", "").strip())
        for m in QUEUE_ROW.finditer(section)
    }
    expected = {q["name"]: (q["min_workers"], q["scale_policy"]) for q in manifest["queues"]}
    if rows != expected:
        for name in sorted(set(rows) | set(expected)):
            if rows.get(name) != expected.get(name):
                errors.append(
                    f"manifest queue {name}: manifest says {expected.get(name)}, "
                    f"v1.2 section 7.1 says {rows.get(name)}"
                )

    levels = {int(m.group(1)): m.group(2).strip() for m in PRIORITY_ROW.finditer(section)}
    manifest_levels = {int(k): v for k, v in manifest["priority"]["levels"].items()}
    if levels != manifest_levels:
        errors.append(f"manifest priority levels {manifest_levels} != v1.2 section 7.1 {levels}")

    flat = " ".join(section.split())
    weights = {m.group(1): float(m.group(2)) for m in FAIRNESS_WEIGHT.finditer(flat)}
    expected_weights = {
        "internal/enterprise": manifest["fairness"]["plan_weights"]["internal_enterprise"],
        "team/builder": manifest["fairness"]["plan_weights"]["team_builder"],
        "pro/personal": manifest["fairness"]["plan_weights"]["pro_personal"],
        "free": manifest["fairness"]["plan_weights"]["free"],
    }
    if weights != expected_weights:
        errors.append(f"manifest fairness weights {expected_weights} != v1.2 {weights}")
    return errors


def _adr_status(root: Path, adr: str) -> str | None:
    number = adr.removeprefix("ADR-")
    matches = sorted((root / "docs" / "adr").glob(f"{number}-*.md"))
    if not matches:
        return None
    for line in matches[0].read_text(encoding="utf-8").splitlines():
        stripped = line.lstrip("- ")
        if stripped.startswith("**Status:**"):
            return stripped.removeprefix("**Status:**").strip()
    return ""


def _code_errors(manifest: dict[str, Any], root: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    notes: list[str] = []
    sys.path.insert(0, str(root))
    try:
        policies = importlib.import_module("services.orchestrator.temporal.policies")
        worker = importlib.import_module("services.orchestrator.temporal.worker")
    finally:
        sys.path.pop(0)

    # --- queues -------------------------------------------------------------
    code_specs = {q.name: q for q in policies.V12_QUEUES}
    for entry in manifest["queues"]:
        spec = code_specs.get(entry["name"])
        if spec is None:
            errors.append(f"required v1.2 queue {entry['name']} is missing from V12_QUEUES")
            continue
        for key in (
            "min_workers",
            "scale_policy",
            "scale_to_zero_forbidden",
            "hard_maximum_required",
            "hard_maximum",
            "enabled",
        ):
            if getattr(spec, key) != entry[key]:
                errors.append(
                    f"{entry['name']}.{key}: code has {getattr(spec, key)!r}, "
                    f"v1.2 requires {entry[key]!r}"
                )
    manifest_names = {q["name"] for q in manifest["queues"]}
    extension_names = {e["name"] for e in manifest["extensions"]}
    removed = {e["name"] for e in manifest["extensions"] if e["classification"] == "removed"}
    kept_extensions = extension_names - removed

    for name in sorted(set(code_specs) - manifest_names):
        errors.append(f"queue {name} is in V12_QUEUES but is not a v1.2 queue in the manifest")
    known = manifest_names | kept_extensions
    for name in policies.TASK_QUEUES:
        if name in removed:
            errors.append(f"queue {name} was removed by the reconciliation and is back")
        elif name not in known:
            errors.append(
                f"queue {name} is undocumented: it is neither a v1.2 queue nor a classified "
                "extension in the manifest"
            )
    if set(policies.FOUNDATION_EXTENSION_QUEUES) != kept_extensions:
        errors.append(
            f"extension queues in code {sorted(policies.FOUNDATION_EXTENSION_QUEUES)} != "
            f"manifest extensions kept {sorted(kept_extensions)}"
        )

    # --- extensions and their decisions ---------------------------------------
    for entry in manifest["extensions"]:
        if entry["classification"] == "removed":
            continue
        status = _adr_status(root, entry["decision"])
        if status is None:
            errors.append(f"extension {entry['name']} cites {entry['decision']}, which is missing")
        elif entry["classification"] == "approved_extension" and not status.startswith("Accepted"):
            errors.append(
                f"extension {entry['name']} is classed approved but {entry['decision']} "
                f"is not Accepted ({status or 'no Status line'})"
            )
        elif entry["classification"] == "awaiting_decision":
            notes.append(
                f"PENDING DECISION: {entry['name']} is an extension awaiting "
                f"{entry['decision']} (status: {status or 'no Status line'}); "
                "it is not presented as v1.2 behaviour"
            )

    # --- priority and fairness ------------------------------------------------
    keys = manifest["priority"]["keys"]
    if dict(policies.PRIORITIES) != keys:
        errors.append(f"PRIORITIES {dict(policies.PRIORITIES)} != manifest keys {keys}")
    if any(not 1 <= v <= 5 for v in policies.PRIORITIES.values()):
        errors.append("PRIORITIES must stay within v1.2's 1-5 range")
    if dict(policies.FAIRNESS_PLAN_WEIGHTS) != manifest["fairness"]["plan_weights"]:
        errors.append(
            f"FAIRNESS_PLAN_WEIGHTS {dict(policies.FAIRNESS_PLAN_WEIGHTS)} != manifest "
            f"{manifest['fairness']['plan_weights']}"
        )

    # --- deployment coverage (F-08) ---------------------------------------------
    deployment = worker.build_worker_deployment(build_id="verify-temporal-policy")
    covered = set(deployment.task_queues)
    deferred = dict(deployment.deferred_queues)
    for entry in manifest["queues"]:
        name = entry["name"]
        disposition = entry["deployment"]["disposition"]
        if disposition == "covered" and name not in covered:
            errors.append(f"required queue {name} is not covered by the worker deployment")
        if disposition == "deferred":
            if name in covered:
                errors.append(
                    f"queue {name} is deferred in the manifest but the deployment covers it"
                )
            if name not in deferred:
                errors.append(
                    f"required queue {name} is neither covered nor explicitly deferred; "
                    "absence is not a deferral"
                )
        if disposition == "covered" and name in deferred:
            errors.append(f"queue {name} is covered but also listed as deferred")
    for entry in manifest["extensions"]:
        if entry["classification"] != "removed" and entry["name"] not in covered:
            errors.append(f"extension {entry['name']} is not covered by the worker deployment")
    for name in sorted(covered - manifest_names - kept_extensions):
        errors.append(f"worker deployment covers {name}, which the manifest does not classify")
    for name in sorted(set(deferred) - manifest_names):
        errors.append(f"worker deployment defers {name}, which is not a v1.2 queue")

    scaling = {s.name: s for s in deployment.scaling}
    for entry in manifest["queues"]:
        if entry["deployment"]["disposition"] != "covered":
            continue
        spec = scaling.get(entry["name"])
        if spec is None:
            errors.append(f"deployment carries no scaling for {entry['name']}")
        elif spec.min_workers != entry["min_workers"] or (
            spec.scale_to_zero_forbidden != entry["scale_to_zero_forbidden"]
        ):
            errors.append(f"deployment scaling for {entry['name']} departs from the manifest")

    unresolved = {u.split(":")[0] for u in worker.unresolved_scaling_requirements(deployment)}
    manifest_open = {i["queue"] for i in manifest["open_items"] if "queue" in i}
    if unresolved != manifest_open:
        errors.append(
            f"unresolved scaling requirements {sorted(unresolved)} != manifest open items "
            f"{sorted(manifest_open)}; an unrecorded gap or a stale open item"
        )
    for item in manifest["open_items"]:
        notes.append(f"OPEN ITEM {item['id']} (owner: {item['owner']})")
    return errors, notes


def verify(root: Path) -> tuple[list[str], list[str]]:
    manifest, errors = _load_manifest(root)
    if manifest is None:
        return errors, []
    errors = _manifest_shape_errors(manifest)
    if errors:
        return errors, []
    code_errors, notes = _code_errors(manifest, root)
    return _reproduction_errors(manifest, root) + code_errors, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args(argv)
    errors, notes = verify(args.root.resolve())
    for note in notes:
        print(note)
    if errors:
        print("Temporal policy verification FAILED:")
        for message in errors:
            print(f"  - {message}")
        return 1
    print("Temporal policy matches the manifest and the v1.2 section 7.1 reproduction.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
