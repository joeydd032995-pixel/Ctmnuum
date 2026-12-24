"""Verify the Foundation CI/CD pipeline against the v1.2 gate order.

`FND-CICD-001`. The expected names and order are parsed from the committed v1.2
report, not imported from the policy file, so editing the policy to match a
drifted workflow still fails.

Failure modes, each reproduced by tests/unit/test_cicd_pipeline_mutations.py:

* a v1.2 gate missing, renamed, or out of order;
* a gate tagged other than V12;
* a non-deferrable gate deferred with a made-up reason;
* a required gate whose workflow job or literal name is absent;
* Terraform claimed implemented while no `.tf` module exists;
* a container base image that is not pinned by digest;
* Temporal workflow replay missing from the pull-request workflow.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
POLICY = Path("docs/implementation/cicd-policy.json")
WORKFLOW = Path(".github/workflows/foundation-cicd.yml")
DOCKERFILE = Path("infra/docker/Dockerfile")
REPORT = Path("docs/source/continuum-v1.2-implementation-specification-report.md")
PACKAGES = Path("docs/implementation/work-packages")
GATE_ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|$")
DIGEST_PIN = re.compile(r"^FROM\s+\S+@sha256:[0-9a-f]{64}(?:\s+AS\s+\S+)?\s*$", re.M)


def _load_json(path: Path) -> dict[str, Any]:
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} must be a JSON object")
    return loaded


def parse_v12_gates(report: Path) -> list[tuple[int, str]]:
    gates: list[tuple[int, str]] = []
    in_table = False
    for line in report.read_text(encoding="utf-8").splitlines():
        if line.strip() == "| Order | Gate |":
            in_table = True
            continue
        if in_table and line.startswith("|---"):
            continue
        if in_table:
            match = GATE_ROW.match(line.strip())
            if match is None:
                break
            gates.append((int(match.group(1)), match.group(2).strip()))
    return gates


def _package_status(root: Path, package_id: str) -> str | None:
    path = root / PACKAGES / f"{package_id}.json"
    if not path.is_file():
        return None
    data = _load_json(path)
    status = data.get("status")
    return status if isinstance(status, str) else None


def verify(root: Path) -> list[str]:
    errors: list[str] = []
    report_gates = parse_v12_gates(root / REPORT)
    if len(report_gates) != 23:
        errors.append(f"v1.2 report CI/CD table has {len(report_gates)} gates, expected 23")
        return errors

    policy_path = root / POLICY
    if not policy_path.is_file():
        return [f"missing {POLICY}"]
    policy = _load_json(policy_path)
    gates = policy.get("gates")
    if not isinstance(gates, list):
        return ["cicd-policy.json: gates must be a list"]

    recorded = []
    for gate in gates:
        if not isinstance(gate, dict):
            errors.append("cicd-policy.json: each gate must be an object")
            continue
        recorded.append((gate.get("order"), gate.get("name")))
        if gate.get("provenance") != "V12":
            errors.append(
                f"gate {gate.get('order')} provenance is {gate.get('provenance')!r}, expected V12"
            )

    if recorded != report_gates:
        errors.append("CI/CD gates are out of order or renamed relative to the v1.2 report")
        missing = [name for _, name in report_gates if name not in {item[1] for item in recorded}]
        for name in missing:
            errors.append(f"v1.2 gate missing from policy: {name}")

    orders = [gate.get("order") for gate in gates if isinstance(gate, dict)]
    if orders != list(range(1, 24)):
        errors.append(f"CI/CD gate order is out of order: {orders}")

    non_deferrable = set(policy.get("non_deferrable") or [])
    workflow_path = root / WORKFLOW
    workflow = workflow_path.read_text(encoding="utf-8") if workflow_path.is_file() else ""
    if not workflow_path.is_file():
        errors.append(f"missing {WORKFLOW}")
    elif "pull_request:" not in workflow:
        errors.append("foundation-cicd.yml must run on pull_request so replay is a merge gate")

    terraform_files = list((root / "infra/terraform").rglob("*.tf"))

    for gate in gates:
        if not isinstance(gate, dict):
            continue
        name = str(gate.get("name"))
        order = gate.get("order")
        implementation = gate.get("implementation")
        through_image = bool(gate.get("foundation_through_image_build"))
        expected_through = isinstance(order, int) and order <= 15
        if through_image is not expected_through:
            errors.append(f"gate {order} foundation_through_image_build does not match order")

        if name in non_deferrable and implementation != "required":
            errors.append(f"{name} is non-deferrable and must stay required")

        if implementation == "deferred":
            blocked_on = gate.get("blocked_on")
            reason = gate.get("deferral_reason")
            if not isinstance(blocked_on, str) or not blocked_on:
                errors.append(f"{name}: deferred gate must name blocked_on")
                continue
            status = _package_status(root, blocked_on)
            if status is None:
                errors.append(f"{name}: blocked_on {blocked_on} is not a registered package")
            elif status == "complete":
                errors.append(f"{name}: blocked_on {blocked_on} is already complete")
            if not isinstance(reason, str) or len(reason) < 20:
                errors.append(f"{name}: deferred gate needs a reasoned deferral")
            continue

        if implementation == "later":
            if through_image:
                errors.append(f"{name}: Foundation image-build gate cannot be marked later")
            continue

        if implementation != "required":
            errors.append(f"{name}: implementation must be required, deferred, or later")
            continue

        if name == "Terraform fmt/validate/plan" and not terraform_files:
            errors.append(
                "Terraform fmt/validate/plan is required but infra/terraform has no .tf modules"
            )

        job = gate.get("workflow_job")
        if not isinstance(job, str) or not job:
            errors.append(f"{name}: required gate must name workflow_job")
            continue
        if workflow and f"  {job}:" not in workflow:
            errors.append(f"{name}: workflow job {job!r} is missing")
        if workflow and name not in workflow:
            errors.append(f"{name}: workflow does not mention the v1.2 gate name")

    dockerfile = root / DOCKERFILE
    if not dockerfile.is_file():
        errors.append(f"missing {DOCKERFILE}")
    else:
        docker_text = dockerfile.read_text(encoding="utf-8")
        if DIGEST_PIN.search(docker_text) is None:
            errors.append("container base image is not pinned by digest")

    if workflow and "Temporal workflow replay" not in workflow:
        errors.append("Temporal workflow replay is missing from the workflow")
    if workflow and "tests/temporal" not in workflow:
        errors.append("Temporal workflow replay does not run tests/temporal")
    if workflow and "sbom" not in workflow.lower():
        errors.append("immutable image + SBOM job does not produce an SBOM")
    if workflow and "digest" not in workflow.lower():
        errors.append("immutable image + SBOM job does not record an image digest")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the Foundation CI/CD pipeline")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args(argv)
    try:
        errors = verify(args.root)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print("CI/CD pipeline matches the v1.2 gate order through image build.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
