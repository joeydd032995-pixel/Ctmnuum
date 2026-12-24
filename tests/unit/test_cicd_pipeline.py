"""FND-CICD-001: the CI/CD policy and pipeline match the v1.2 gate order.

Literal gate names and order are taken from the v1.2 report's CI/CD table, not
from the policy file or the verifier under test. A test that reads the expected
order out of the module it is checking cannot fail when that module drifts.
"""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "docs/implementation/cicd-policy.json"
WORKFLOW = ROOT / ".github/workflows/foundation-cicd.yml"
REPORT = ROOT / "docs/source/continuum-v1.2-implementation-specification-report.md"

# [V12] CI/CD table, docs/source/continuum-v1.2-implementation-specification-report.md
V12_GATES: tuple[tuple[int, str], ...] = (
    (1, "checkout/provenance"),
    (2, "secret scan"),
    (3, "format/lint"),
    (4, "Python + TypeScript typecheck"),
    (5, "unit/property tests"),
    (6, "JSON Schema validation"),
    (7, "fresh DB migration"),
    (8, "previous-release migration"),
    (9, "RLS adversarial test"),
    (10, "Temporal workflow replay"),
    (11, "Helm lint/render"),
    (12, "Kubernetes policy validation"),
    (13, "Terraform fmt/validate/plan"),
    (14, "dependency/container/IaC scan"),
    (15, "immutable image + SBOM"),
    (16, "kind integration"),
    (17, "Neon PR-branch E2E"),
    (18, "golden eval smoke"),
    (19, "adversarial/security smoke"),
    (20, "staging deploy"),
    (21, "full regression/evaluation"),
    (22, "worker/API canary"),
    (23, "production promotion"),
)


class CicdPolicyLiteralTests(unittest.TestCase):
    def test_v12_report_still_lists_the_twenty_three_gates_in_order(self) -> None:
        text = REPORT.read_text(encoding="utf-8")
        positions = []
        for order, name in V12_GATES:
            needle = f"| {order} | {name} |"
            index = text.find(needle)
            self.assertNotEqual(index, -1, f"v1.2 report is missing literal gate {needle!r}")
            positions.append(index)
        self.assertEqual(positions, sorted(positions), "v1.2 CI/CD gates are out of order")

    def test_policy_records_every_v12_gate_with_the_literal_name_and_order(self) -> None:
        policy = json.loads(POLICY.read_text(encoding="utf-8"))
        recorded = [(gate["order"], gate["name"]) for gate in policy["gates"]]
        self.assertEqual(recorded, list(V12_GATES))
        for gate in policy["gates"]:
            self.assertEqual(gate["provenance"], "V12")

    def test_foundation_scope_is_through_image_build(self) -> None:
        policy = json.loads(POLICY.read_text(encoding="utf-8"))
        through_image = [gate for gate in policy["gates"] if gate["order"] <= 15]
        later = [gate for gate in policy["gates"] if gate["order"] > 15]
        self.assertEqual(len(through_image), 15)
        self.assertTrue(
            all(gate["foundation_through_image_build"] is True for gate in through_image)
        )
        self.assertTrue(all(gate["foundation_through_image_build"] is False for gate in later))

    def test_workflow_file_exists(self) -> None:
        self.assertTrue(WORKFLOW.is_file(), f"missing {WORKFLOW.relative_to(ROOT)}")


class CicdVerifierTests(unittest.TestCase):
    def test_verifier_accepts_the_unmutated_repository(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "scripts.verify_cicd_pipeline"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("CI/CD pipeline matches the v1.2 gate order", proc.stdout)

    def test_replay_is_a_pull_request_merge_gate(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("pull_request:", workflow)
        self.assertIn("Temporal workflow replay", workflow)
        self.assertIn("tests/temporal", workflow)

    def test_image_job_records_an_immutable_digest_and_sbom(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("immutable image + SBOM", workflow)
        self.assertIn("digest", workflow.lower())
        self.assertIn("sbom", workflow.lower())
        dockerfile = ROOT / "infra/docker/Dockerfile"
        self.assertTrue(dockerfile.is_file())
        docker_text = dockerfile.read_text(encoding="utf-8")
        self.assertIn("@sha256:", docker_text, "base image must be pinned by digest")


if __name__ == "__main__":
    unittest.main()
