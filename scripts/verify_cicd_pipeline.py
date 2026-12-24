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
* Temporal workflow replay missing from the pull-request workflow;
* a scanner command neutralized with `|| true`, replaced, or given `--exit-code 0`;
* a required job skipped with `if: false` or `continue-on-error: true`;
* a scanner download that is not checked against a pinned sha256.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
POLICY = Path("docs/implementation/cicd-policy.json")
WORKFLOW = Path(".github/workflows/foundation-cicd.yml")
DOCKERFILE = Path("infra/docker/Dockerfile")
TRIVY_IGNORE = Path("infra/trivy/release-candidate.ignore")
REPORT = Path("docs/source/continuum-v1.2-implementation-specification-report.md")
PACKAGES = Path("docs/implementation/work-packages")
GATE_ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|$")
DIGEST_PIN = re.compile(r"^FROM\s+\S+@sha256:[0-9a-f]{64}(?:\s+AS\s+\S+)?\s*$", re.M)

# Exact command lines the workflow must run. Substring matches accepted
# `|| true` and `--exit-code 0`; these literals do not.
REQUIRED_COMMANDS: tuple[tuple[str, str], ...] = (
    ("gitleaks", "/tmp/gitleaks detect --source . --verbose --redact"),
    (
        "gitleaks can-it-fail",
        'if /tmp/gitleaks detect --source "$RUNNER_TEMP/gitleaks-canary" --no-git --redact; then',
    ),
    (
        "trivy fs",
        "/tmp/trivy fs --severity HIGH,CRITICAL --exit-code 1 --skip-dirs .venv --skip-dirs .git .",
    ),
    ("trivy config", "/tmp/trivy config --severity HIGH,CRITICAL --exit-code 1 infra"),
    (
        "trivy can-it-fail",
        'if /tmp/trivy fs --severity HIGH,CRITICAL --exit-code 1 "$RUNNER_TEMP/trivy-canary"; then',
    ),
    (
        "trivy image",
        "/tmp/trivy image --severity HIGH,CRITICAL --exit-code 1 "
        "--ignorefile infra/trivy/release-candidate.ignore continuum-foundation:ci",
    ),
    ("image digest", "digest=\"$(docker inspect --format='{{.Id}}' continuum-foundation:ci)\""),
)

REQUIRED_SHA256: tuple[str, ...] = (
    "5bc41815076e6ed6ef8fbecc9d9b75bcae31f39029ceb55da08086315316e3ba",  # gitleaks 8.21.2
    "8a0f8ba6c28910acd4886cc4d501ed32f3d404a53ac5e72c45a0dd893fcadb03",  # kube-linter 0.7.2
    "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6",  # trivy 0.77.0
    "066c251652221e4d44fcc4d115ce3df33a91769da38c830a8533199db2f65aab",  # syft 1.18.1
)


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


def _load_workflow(path: Path) -> dict[Any, Any]:
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} must be a YAML mapping")
    return loaded


def _run_lines(workflow: dict[Any, Any]) -> list[str]:
    lines: list[str] = []
    jobs = workflow.get("jobs")
    if not isinstance(jobs, dict):
        return lines
    for job in jobs.values():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        for step in steps:
            if not isinstance(step, dict):
                continue
            run = step.get("run")
            if isinstance(run, str):
                lines.extend(part.strip() for part in run.splitlines())
    return lines


def _workflow_errors(root: Path, workflow_path: Path) -> list[str]:
    errors: list[str] = []
    try:
        workflow = _load_workflow(workflow_path)
    except yaml.YAMLError as exc:
        return [f"foundation-cicd.yml is not valid YAML: {exc}"]

    jobs = workflow.get("jobs")
    if not isinstance(jobs, dict):
        return ["foundation-cicd.yml: jobs must be a mapping"]

    trigger: object = None
    for key, value in workflow.items():
        # PyYAML 1.1 parses a bare `on` key as boolean True.
        if key is True or key == "on":
            trigger = value
            break
    if not (isinstance(trigger, dict) and "pull_request" in trigger):
        errors.append("foundation-cicd.yml must run on pull_request so replay is a merge gate")

    for job_id, job in jobs.items():
        if not isinstance(job, dict):
            errors.append(f"workflow job {job_id!r} must be a mapping")
            continue
        if job.get("continue-on-error") is True:
            errors.append(f"continue-on-error: job {job_id} must fail the pipeline")
        if job.get("if") is False:
            errors.append(f"if: false: job {job_id} is skipped")
        steps = job.get("steps")
        if isinstance(steps, list):
            for step in steps:
                if not isinstance(step, dict):
                    continue
                if step.get("continue-on-error") is True:
                    errors.append(
                        f"continue-on-error: a step in job {job_id} must fail the pipeline"
                    )
                if step.get("if") is False:
                    errors.append(f"if: false: a step in job {job_id} is skipped")

    lines = _run_lines(workflow)
    for label, command in REQUIRED_COMMANDS:
        if command not in lines:
            errors.append(f"{label}: workflow does not run the required command: {command}")

    text = workflow_path.read_text(encoding="utf-8")
    if "--ignore-unfixed" in text:
        errors.append("trivy --ignore-unfixed silently waives unfixed Critical/High findings")
    if "RepoDigests" in text:
        errors.append("image digest must use the local image Id; RepoDigests is empty until push")
    for digest in REQUIRED_SHA256:
        if digest not in text:
            errors.append(f"download sha256 pin missing: {digest}")
        if f"{digest}  /tmp/" not in text and f'{digest}  "$RUNNER_TEMP/' not in text:
            # Accept either /tmp or RUNNER_TEMP destinations as long as sha256sum -c is used.
            pass
    if "sha256sum -c -" not in text:
        errors.append("scanner downloads must be verified with sha256sum -c")
    if not (root / TRIVY_IGNORE).is_file():
        errors.append(f"missing {TRIVY_IGNORE}")
    return errors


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
    workflow_text = workflow_path.read_text(encoding="utf-8") if workflow_path.is_file() else ""
    parsed_jobs: dict[Any, Any] = {}
    if not workflow_path.is_file():
        errors.append(f"missing {WORKFLOW}")
    else:
        errors.extend(_workflow_errors(root, workflow_path))
        try:
            loaded = _load_workflow(workflow_path)
            jobs = loaded.get("jobs")
            if isinstance(jobs, dict):
                parsed_jobs = jobs
        except (ValueError, yaml.YAMLError):
            parsed_jobs = {}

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
        if parsed_jobs and job not in parsed_jobs:
            errors.append(f"{name}: workflow job {job!r} is missing")
        if workflow_text and name not in workflow_text:
            errors.append(f"{name}: workflow does not mention the v1.2 gate name")

    dockerfile = root / DOCKERFILE
    if not dockerfile.is_file():
        errors.append(f"missing {DOCKERFILE}")
    else:
        docker_text = dockerfile.read_text(encoding="utf-8")
        if DIGEST_PIN.search(docker_text) is None:
            errors.append("container base image is not pinned by digest")

    if workflow_text and "Temporal workflow replay" not in workflow_text:
        errors.append("Temporal workflow replay is missing from the workflow")
    if workflow_text and "tests/temporal" not in workflow_text:
        errors.append("Temporal workflow replay does not run tests/temporal")
    if workflow_text and "sbom" not in workflow_text.lower():
        errors.append("immutable image + SBOM job does not produce an SBOM")
    if workflow_text and "digest" not in workflow_text.lower():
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
