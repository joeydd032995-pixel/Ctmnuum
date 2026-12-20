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


def _sandbox_silent(v: dict[str, Any]) -> None:
    v["deferredPools"] = [d for d in v["deferredPools"] if d["queue"] != "continuum.sandbox"]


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
        "sandbox neither rendered nor deferred",
        _sandbox_silent,
        "continuum.sandbox: enabled but has no pool and no reasoned deferral",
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

    def test_workflow_queue_type_on_an_activity_pool_is_rejected(self) -> None:
        path = self.tmp / "infra/helm/continuum-workers/templates/workers.yaml"
        text = path.read_text()
        self.assertIn('queueTypes: "activity"', text)
        path.write_text(text.replace('queueTypes: "activity"', 'queueTypes: "workflow"'))
        proc = self.run_verifier()
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("continuum.interactive: KEDA queueTypes is 'workflow'", proc.stderr)
        self.assertIn("continuum.batch: KEDA queueTypes is 'workflow'", proc.stderr)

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
