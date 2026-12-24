"""Mutation tests for scripts/verify_cicd_pipeline.py (FND-CICD-001).

Each case copies the verifier inputs, applies one corruption, runs the real
verifier, and requires a non-zero exit plus the specific diagnostic. A missing
tool is an error, not a skip.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
POLICY = "docs/implementation/cicd-policy.json"
WORKFLOW = ".github/workflows/foundation-cicd.yml"
DOCKERFILE = "infra/docker/Dockerfile"
COPIED = (
    "scripts",
    ".github/workflows",
    "infra/docker",
    "infra/trivy",
    "docs/implementation",
    "docs/source",
)

Mutator = Callable[[Path], None]


def _digest_tree(root: Path) -> str:
    hasher = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            hasher.update(path.relative_to(root).as_posix().encode())
            hasher.update(path.read_bytes())
    return hasher.hexdigest()


def _load_policy(root: Path) -> dict[str, Any]:
    loaded = json.loads((root / POLICY).read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise AssertionError("cicd-policy.json must be an object")
    return loaded


def _write_policy(root: Path, policy: dict[str, Any]) -> None:
    (root / POLICY).write_text(json.dumps(policy, indent=2) + "\n", encoding="utf-8")


def _drop_secret_scan_gate(root: Path) -> None:
    policy = _load_policy(root)
    policy["gates"] = [gate for gate in policy["gates"] if gate["name"] != "secret scan"]
    _write_policy(root, policy)


def _rename_secret_scan(root: Path) -> None:
    policy = _load_policy(root)
    for gate in policy["gates"]:
        if gate["order"] == 2:
            gate["name"] = "credential scan"
    _write_policy(root, policy)


def _swap_lint_and_secret_scan(root: Path) -> None:
    policy = _load_policy(root)
    policy["gates"][1]["order"], policy["gates"][2]["order"] = 3, 2
    policy["gates"] = sorted(policy["gates"], key=lambda gate: gate["order"])
    _write_policy(root, policy)


def _mark_terraform_implemented_without_module(root: Path) -> None:
    policy = _load_policy(root)
    for gate in policy["gates"]:
        if gate["order"] == 13:
            gate["implementation"] = "required"
            gate.pop("blocked_on", None)
            gate.pop("deferral_reason", None)
    _write_policy(root, policy)


def _defer_secret_scan(root: Path) -> None:
    policy = _load_policy(root)
    for gate in policy["gates"]:
        if gate["order"] == 2:
            gate["implementation"] = "deferred"
            gate["blocked_on"] = "FND-CICD-001"
            gate["deferral_reason"] = "because I said so"
    _write_policy(root, policy)


def _remove_secret_scan_job(root: Path) -> None:
    path = root / WORKFLOW
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("secret scan", "removed-scan"), encoding="utf-8")


def _unpin_base_image(root: Path) -> None:
    path = root / DOCKERFILE
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("@sha256:", ":"), encoding="utf-8")


def _drop_replay_from_workflow(root: Path) -> None:
    path = root / WORKFLOW
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("Temporal workflow replay", "temporal-check"), encoding="utf-8")


def _tag_gate_as_decision(root: Path) -> None:
    policy = _load_policy(root)
    policy["gates"][0]["provenance"] = "DECISION"
    _write_policy(root, policy)


def _gitleaks_or_true(root: Path) -> None:
    path = root / WORKFLOW
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace(
            "/tmp/gitleaks detect --source . --verbose --redact",
            "/tmp/gitleaks detect --source . --verbose --redact || true",
        ),
        encoding="utf-8",
    )


def _gitleaks_replaced_by_echo(root: Path) -> None:
    path = root / WORKFLOW
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("/tmp/gitleaks detect --source . --verbose --redact", "echo skipped-gitleaks"),
        encoding="utf-8",
    )


def _trivy_config_exit_zero(root: Path) -> None:
    path = root / WORKFLOW
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace(
            "/tmp/trivy config --severity HIGH,CRITICAL --exit-code 1 infra",
            "/tmp/trivy config --severity HIGH,CRITICAL --exit-code 0 infra",
        ),
        encoding="utf-8",
    )


def _trivy_image_exit_zero(root: Path) -> None:
    path = root / WORKFLOW
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace(
            "/tmp/trivy image --severity HIGH,CRITICAL --exit-code 1 "
            "--ignorefile infra/trivy/release-candidate.ignore continuum-foundation:ci",
            "/tmp/trivy image --severity HIGH,CRITICAL --exit-code 0 "
            "--ignorefile infra/trivy/release-candidate.ignore continuum-foundation:ci",
        ),
        encoding="utf-8",
    )


def _continue_on_error_secret_scan(root: Path) -> None:
    path = root / WORKFLOW
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace(
            "  secret-scan:\n    name: secret scan\n",
            "  secret-scan:\n    name: secret scan\n    continue-on-error: true\n",
        ),
        encoding="utf-8",
    )


def _if_false_secret_scan(root: Path) -> None:
    path = root / WORKFLOW
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace(
            "  secret-scan:\n    name: secret scan\n",
            "  secret-scan:\n    name: secret scan\n    if: false\n",
        ),
        encoding="utf-8",
    )


MUTATIONS: list[tuple[str, Mutator, str]] = [
    ("drop the secret-scan gate from the policy", _drop_secret_scan_gate, "secret scan"),
    ("rename secret scan away from the v1.2 literal", _rename_secret_scan, "secret scan"),
    ("swap secret scan and format/lint order", _swap_lint_and_secret_scan, "out of order"),
    (
        "claim Terraform is implemented while FND-INFRA-001 is incomplete",
        _mark_terraform_implemented_without_module,
        "Terraform fmt/validate/plan",
    ),
    ("defer secret scan with a made-up reason", _defer_secret_scan, "secret scan"),
    ("remove the secret-scan job from the workflow", _remove_secret_scan_job, "secret scan"),
    ("unpin the container base image digest", _unpin_base_image, "digest"),
    (
        "drop Temporal replay from the workflow",
        _drop_replay_from_workflow,
        "Temporal workflow replay",
    ),
    ("retag a v1.2 gate as DECISION", _tag_gate_as_decision, "provenance"),
    ("neutralize gitleaks with || true", _gitleaks_or_true, "gitleaks"),
    ("replace gitleaks with echo", _gitleaks_replaced_by_echo, "gitleaks"),
    ("let trivy config succeed with --exit-code 0", _trivy_config_exit_zero, "trivy config"),
    ("let trivy image succeed with --exit-code 0", _trivy_image_exit_zero, "trivy image"),
    (
        "continue-on-error on the secret-scan job",
        _continue_on_error_secret_scan,
        "continue-on-error",
    ),
    ("if: false on the secret-scan job", _if_false_secret_scan, "if: false"),
]


class CicdPipelineMutationTests(unittest.TestCase):
    def test_unmutated_copy_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy(root)
            proc = self._verify(root)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_every_mutation_is_rejected_for_its_own_reason(self) -> None:
        original = _digest_tree(ROOT)
        for name, mutate, diagnostic in MUTATIONS:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self._copy(root)
                mutate(root)
                proc = self._verify(root)
                output = proc.stdout + proc.stderr
                self.assertNotEqual(proc.returncode, 0, f"{name} was accepted:\n{output}")
                self.assertIn(
                    diagnostic, output, f"{name} rejected for the wrong reason:\n{output}"
                )
        self.assertEqual(_digest_tree(ROOT), original, "mutation tests mutated the real repository")

    def _copy(self, root: Path) -> None:
        for relative in COPIED:
            source = ROOT / relative
            if source.is_dir():
                shutil.copytree(source, root / relative, dirs_exist_ok=True)
            elif source.is_file():
                destination = root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
        for relative in (POLICY, WORKFLOW, DOCKERFILE):
            source = ROOT / relative
            if source.is_file():
                destination = root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)

    def _verify(self, root: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "scripts.verify_cicd_pipeline", "--root", str(root)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )


if __name__ == "__main__":
    unittest.main()
