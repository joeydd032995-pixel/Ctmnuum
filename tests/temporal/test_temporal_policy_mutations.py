"""Mutation tests: corrupt one thing, run the real verifier, expect it to refuse.

A test that cannot fail is a defect. Each case copies the verifier's inputs into a
temporary tree, applies exactly one corruption, runs
`python -m scripts.verify_temporal_policy` as a subprocess, and requires a
non-zero exit *and* the specific diagnostic, so a mutation rejected for an
unrelated reason (an import error, say) does not count as caught. The original
files are hashed before and after to prove nothing leaked.

Bytecode is not copied or written: the repository has been burned once by a
stale `.pyc` serving the pre-mutation module and silently invalidating a control.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
POLICIES = "services/orchestrator/temporal/policies.py"
WORKER = "services/orchestrator/temporal/worker.py"
MANIFEST = "docs/implementation/temporal-policy.json"
COMPANION = "docs/spec/Continuum_v1.2_Core_Implementation_Artifact.derived.md"

COPIED = ("services", "scripts", "docs/adr")
COPIED_FILES = (MANIFEST, COMPANION)

# (name, file, old, new, diagnostic that must appear)
MUTATIONS: list[tuple[str, str, str, str, str]] = [
    (
        "remove a required v1.2 queue",
        POLICIES,
        '    TaskQueueSpec("continuum.batch", 0, "KEDA scale-to-zero", False, False, True),\n',
        "",
        "required v1.2 queue continuum.batch is missing",
    ),
    (
        "add an undocumented queue",
        POLICIES,
        "FOUNDATION_EXTENSION_QUEUES: tuple[str, ...] = (FOUNDATION_TASK_QUEUE,)",
        "FOUNDATION_EXTENSION_QUEUES: tuple[str, ...] = "
        '(FOUNDATION_TASK_QUEUE, "continuum.shadow")',
        "queue continuum.shadow is undocumented",
    ),
    (
        "reintroduce a queue the reconciliation removed",
        POLICIES,
        "FOUNDATION_EXTENSION_QUEUES: tuple[str, ...] = (FOUNDATION_TASK_QUEUE,)",
        "FOUNDATION_EXTENSION_QUEUES: tuple[str, ...] = "
        '(FOUNDATION_TASK_QUEUE, "continuum.standard")',
        "was removed by the reconciliation and is back",
    ),
    (
        "invert one priority (action completion becomes lowest)",
        POLICIES,
        '"action_completion": 1,',
        '"action_completion": 5,',
        "PRIORITIES",
    ),
    (
        "restore the pre-reconciliation 10-80 scale",
        POLICIES,
        '"interactive": 2,',
        '"interactive": 80,',
        "PRIORITIES",
    ),
    (
        "let continuum.actions scale to zero",
        POLICIES,
        'TaskQueueSpec("continuum.actions", 2, "HPA; no scale-to-zero", True, False, True)',
        'TaskQueueSpec("continuum.actions", 0, "HPA; no scale-to-zero", False, False, True)',
        "continuum.actions.min_workers",
    ),
    (
        "lower continuum.control below its two-worker minimum",
        POLICIES,
        'TaskQueueSpec("continuum.control", 2,',
        'TaskQueueSpec("continuum.control", 1,',
        "continuum.control.min_workers",
    ),
    (
        "drop the sandbox hard-maximum requirement",
        POLICIES,
        '"KEDA with hard maximum", False, True, True, 2)',
        '"KEDA with hard maximum", False, False, True, 2)',
        "continuum.sandbox.hard_maximum_required",
    ),
    (
        "enable the gpu queue v1.2 says is disabled",
        POLICIES,
        '"Disabled until configured", False, False, False)',
        '"Disabled until configured", False, False, True)',
        "continuum.gpu.enabled",
    ),
    (
        "change a fairness plan weight",
        POLICIES,
        '"free": 0.5,',
        '"free": 1.0,',
        "FAIRNESS_PLAN_WEIGHTS",
    ),
    (
        "worker deployment stops covering continuum.actions",
        WORKER,
        "task_queues=TASK_QUEUES,",
        'task_queues=tuple(q for q in TASK_QUEUES if q != "continuum.actions"),',
        "required queue continuum.actions is not covered by the worker deployment",
    ),
    (
        "worker deployment stops covering a queue and defers nothing",
        WORKER,
        "task_queues=TASK_QUEUES,",
        'task_queues=tuple(q for q in TASK_QUEUES if q != "continuum.sandbox"),',
        "required queue continuum.sandbox is not covered by the worker deployment",
    ),
    (
        "silently drop the gpu deferral (absence is not a deferral)",
        POLICIES,
        '    "continuum.gpu": "v1.2 section 7.1: Disabled until configured",\n',
        "",
        "neither covered nor explicitly deferred",
    ),
    (
        "manifest edited away from v1.2 (control minimum)",
        MANIFEST,
        '"responsibility": "Workflow coordination",\n      "min_workers": 2,',
        '"responsibility": "Workflow coordination",\n      "min_workers": 0,',
        "v1.2 section 7.1 says",
    ),
    (
        "reproduction of v1.2 edited away from the manifest (actions minimum)",
        COMPANION,
        "| `continuum.actions` | External side effects | 2 |",
        "| `continuum.actions` | External side effects | 0 |",
        "v1.2 section 7.1 says",
    ),
    (
        "ADR-0011 reverted to Proposed while the manifest still approves the extension",
        "docs/adr/0011-foundation-task-queue-extension-and-v12-queue-reconciliation.md",
        "- **Status:** Accepted\n",
        "- **Status:** Proposed\n",
        "is not Accepted",
    ),
    (
        "extension no longer classified by the manifest",
        MANIFEST,
        '"name": "continuum.foundation",',
        '"name": "continuum.foundation-renamed",',
        "continuum.foundation is undocumented",
    ),
    (
        "sandbox hard maximum removed from the code",
        POLICIES,
        '"KEDA with hard maximum", False, True, True, 2)',
        '"KEDA with hard maximum", False, True, True)',
        "continuum.sandbox.hard_maximum: code has None",
    ),
    (
        "sandbox hard maximum changed in the code",
        POLICIES,
        '"KEDA with hard maximum", False, True, True, 2)',
        '"KEDA with hard maximum", False, True, True, 3)',
        "continuum.sandbox.hard_maximum: code has 3",
    ),
    (
        "a stale open item for the sandbox maximum is put back",
        MANIFEST,
        '"open_items": [',
        '"open_items": [{"id": "X", "queue": "continuum.sandbox", "statement": "s", '
        '"owner": "o", "acceptance": "a"},',
        "an unrecorded gap or a stale open item",
    ),
]


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(tree: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(
        [sys.executable, "-m", "scripts.verify_temporal_policy", "--root", str(tree)],
        cwd=tree,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


class TemporalPolicyMutationTests(unittest.TestCase):
    def _build_tree(self, tmp: str) -> Path:
        tree = Path(tmp) / "repo"
        for directory in COPIED:
            shutil.copytree(
                ROOT / directory,
                tree / directory,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
        for rel in COPIED_FILES:
            (tree / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, tree / rel)
        return tree

    def test_the_unmutated_copy_passes(self) -> None:
        """Without this, every 'caught' below could be a broken fixture."""
        with tempfile.TemporaryDirectory() as tmp:
            result = _run(self._build_tree(tmp))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_every_mutation_is_rejected_for_its_own_reason(self) -> None:
        watched = [ROOT / POLICIES, ROOT / WORKER, ROOT / MANIFEST, ROOT / COMPANION]
        before = [_digest(p) for p in watched]
        for name, rel, old, new, diagnostic in MUTATIONS:
            with self.subTest(mutation=name), tempfile.TemporaryDirectory() as tmp:
                tree = self._build_tree(tmp)
                target = tree / rel
                text = target.read_text(encoding="utf-8")
                self.assertEqual(
                    text.count(old), 1, f"needle must occur exactly once in {rel}: {old[:50]!r}"
                )
                target.write_text(text.replace(old, new), encoding="utf-8")
                result = _run(tree)
                output = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0, f"NOT CAUGHT: {name}\n{output}")
                self.assertIn(diagnostic, output, f"rejected for the wrong reason: {name}")
        self.assertEqual(before, [_digest(p) for p in watched], "a mutation leaked into the repo")


if __name__ == "__main__":
    unittest.main()
