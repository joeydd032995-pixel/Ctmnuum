"""Mutation tests for scripts/verify_worker_pools.py (FND-DEPLOY-001).

Corrupt one value in a copy of the chart, run the real verifier as a subprocess, and
require a non-zero exit AND the specific diagnostic. A missing `helm` is an error, not a
skip: a test that skips when its tool is absent cannot fail, which is a defect here.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
VALUES = "infra/helm/continuum-workers/values.yaml"
COPIED = ("scripts", "infra/helm")
COPIED_FILES = ("docs/implementation/temporal-policy.json",)
HELM = os.environ.get("HELM_BIN") or shutil.which("helm")

Mutator = Callable[[dict[str, Any]], None]


def _pool(values: dict[str, Any], queue: str) -> dict[str, Any]:
    return next(p for p in values["pools"] if p["queue"] == queue)


def _drop_actions(v: dict[str, Any]) -> None:
    v["pools"] = [p for p in v["pools"] if p["queue"] != "continuum.actions"]


def _actions_to_keda_zero(v: dict[str, Any]) -> None:
    pool = _pool(v, "continuum.actions")
    pool["scaler"], pool["minReplicas"] = "keda", 0


def _control_floor_one(v: dict[str, Any]) -> None:
    _pool(v, "continuum.control")["minReplicas"] = 1


def _render_gpu(v: dict[str, Any]) -> None:
    v["pools"].append(
        {"queue": "continuum.gpu", "scaler": "hpa", "minReplicas": 1, "maxReplicas": 2}
    )


def _shadow_queue(v: dict[str, Any]) -> None:
    v["pools"].append(
        {"queue": "continuum.shadow", "scaler": "hpa", "minReplicas": 1, "maxReplicas": 2}
    )


def _drop_sandbox(v: dict[str, Any]) -> None:
    v["pools"] = [p for p in v["pools"] if p["queue"] != "continuum.sandbox"]


def _sandbox_max_three(v: dict[str, Any]) -> None:
    _pool(v, "continuum.sandbox")["maxReplicas"] = 3


def _sandbox_on_hpa(v: dict[str, Any]) -> None:
    pool = _pool(v, "continuum.sandbox")
    pool["scaler"], pool["minReplicas"] = "hpa", 1


def _interactive_max_twenty(v: dict[str, Any]) -> None:
    _pool(v, "continuum.interactive")["maxReplicas"] = 20


def _interactive_default_resources(v: dict[str, Any]) -> None:
    del _pool(v, "continuum.interactive")["resources"]


def _polling_thirty(v: dict[str, Any]) -> None:
    v["keda"]["pollingIntervalSeconds"] = 30


def _interactive_to_hpa(v: dict[str, Any]) -> None:
    _pool(v, "continuum.interactive")["scaler"] = "hpa"


def _control_max_below_floor(v: dict[str, Any]) -> None:
    _pool(v, "continuum.control")["maxReplicas"] = 1


def _defer_interactive(v: dict[str, Any]) -> None:
    v["pools"] = [p for p in v["pools"] if p["queue"] != "continuum.interactive"]
    v["deferredPools"].append({"queue": "continuum.interactive", "reason": "because I said so"})


MUTATIONS: list[tuple[str, Mutator, str]] = [
    ("remove the actions pool", _drop_actions, "continuum.actions: enabled but has no pool"),
    (
        "actions on KEDA with a floor of zero",
        _actions_to_keda_zero,
        "continuum.actions: v1.2 forbids scale-to-zero but the floor is 0",
    ),
    (
        "control floor below v1.2 minimum",
        _control_floor_one,
        "continuum.control: floor 1 is below v1.2 minimum 2",
    ),
    ("render the disabled gpu queue", _render_gpu, "continuum.gpu: disabled in the manifest"),
    ("unclassified queue", _shadow_queue, "continuum.shadow: pool for a queue the manifest"),
    (
        "sandbox pool dropped without a recorded deferral",
        _drop_sandbox,
        "continuum.sandbox: enabled but has no pool and no reasoned deferral",
    ),
    (
        "sandbox maximum changed from the recorded 2",
        _sandbox_max_three,
        "continuum.sandbox: maximum 3 departs from the recorded hard maximum 2",
    ),
    (
        "sandbox moved to an HPA",
        _sandbox_on_hpa,
        "continuum.sandbox: a hard maximum needs a KEDA ScaledObject",
    ),
    (
        "interactive maximum lowered from v1.2's 50",
        _interactive_max_twenty,
        "continuum.interactive: maximum 20 departs from v1.2's 50",
    ),
    (
        "interactive loses its v1.2 resources",
        _interactive_default_resources,
        "continuum.interactive: container resources depart from v1.2",
    ),
    (
        "KEDA polling interval changed",
        _polling_thirty,
        "KEDA pollingInterval is 30",
    ),
    (
        "control maximum below its floor",
        _control_max_below_floor,
        "continuum.control: maximum 1 is below the floor 2",
    ),
    (
        "required pool dropped behind a made-up deferral",
        _defer_interactive,
        "continuum.interactive: deferral is not recorded in the manifest",
    ),
    (
        "interactive on HPA instead of KEDA",
        _interactive_to_hpa,
        "continuum.interactive: manifest policy 'KEDA + Worker Controller' but rendered",
    ),
]


def _digest(root: Path) -> str:
    h = hashlib.sha256()
    for rel in (VALUES, "infra/helm/continuum-workers/templates/workers.yaml", *COPIED_FILES):
        h.update((root / rel).read_bytes())
    return h.hexdigest()


class WorkerPoolMutationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertIsNotNone(HELM, "helm is required; set HELM_BIN or put helm on PATH")
        self.tmp = Path(tempfile.mkdtemp(prefix="pools-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for d in COPIED:
            shutil.copytree(
                ROOT / d, self.tmp / d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
            )
        for f in COPIED_FILES:
            (self.tmp / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / f, self.tmp / f)

    def run_verifier(self) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        return subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "scripts.verify_worker_pools",
                "--root",
                str(self.tmp),
                "--helm",
                str(HELM),
            ],
            cwd=self.tmp,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_unmutated_copy_passes(self) -> None:
        proc = self.run_verifier()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("SRC-003 is NOT resolved", proc.stdout)

    def _template_mutation(self, old: str, new: str, diagnostics: tuple[str, ...]) -> None:
        path = self.tmp / "infra/helm/continuum-workers/templates/workers.yaml"
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new))
        proc = self.run_verifier()
        self.assertEqual(proc.returncode, 1, proc.stderr)
        for diagnostic in diagnostics:
            self.assertIn(diagnostic, proc.stderr)

    def test_workflow_queue_type_on_an_activity_pool_is_rejected(self) -> None:
        self._template_mutation(
            'queueTypes: "activity"',
            'queueTypes: "workflow"',
            (
                "continuum.interactive: KEDA queueTypes is 'workflow'",
                "continuum.batch: KEDA queueTypes is 'workflow'",
                "continuum.sandbox: KEDA queueTypes is 'workflow'",
            ),
        )

    def test_a_writable_root_filesystem_is_rejected(self) -> None:
        self._template_mutation(
            "readOnlyRootFilesystem: true",
            "readOnlyRootFilesystem: false",
            ("continuum.control: security control missing: readOnlyRootFilesystem",),
        )

    def test_dropping_the_tmp_mount_is_rejected(self) -> None:
        self._template_mutation(
            "mountPath: /tmp",
            "mountPath: /var/tmp",
            ("read-only root filesystem without an explicit /tmp mount",),
        )

    def test_every_mutation_is_rejected_for_its_own_reason(self) -> None:
        before = _digest(ROOT)
        for name, mutate, diagnostic in MUTATIONS:
            with self.subTest(mutation=name):
                path = self.tmp / VALUES
                original = path.read_text()
                values = yaml.safe_load(original)
                mutate(values)
                path.write_text(yaml.safe_dump(values, sort_keys=False))
                try:
                    proc = self.run_verifier()
                finally:
                    path.write_text(original)
                self.assertEqual(proc.returncode, 1, f"{name}: {proc.stderr}")
                self.assertIn(diagnostic, proc.stderr, name)
        self.assertEqual(before, _digest(ROOT), "mutation leaked into the real tree")


if __name__ == "__main__":
    unittest.main()
