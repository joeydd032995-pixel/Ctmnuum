"""Mutation probes for the FND-TEMP / FND-SPEC2-G2 evidence.

Runs only the Temporal tests that need no Temporal server (the sandbox cannot
download one). Usage: python -I temporal_probes.py <repo> <python-with-temporalio>
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(sys.argv[1]).resolve()
PY = os.path.abspath(sys.argv[2])  # not resolve(): keep the venv symlink
POL = "services/orchestrator/temporal/policies.py"
WF = "services/orchestrator/temporal/workflows.py"

# Tests that need a Temporal server error here regardless of the mutation;
# excluding them keeps a probe's verdict about the assertions, not the network.
SERVER_TESTS = (
    "test_foundation_workflow_executes_through_temporal_worker",
    "test_invalid_request_fails_execution_without_workflow_task_retry_loop",
    "test_current_history_records_patch_marker_and_replays",
    "test_current_workflow_replays_pre_patch_history",
    "test_versioned_worker_covers_and_executes_foundation_queue",
)

PROBES = [
    ("CAN max_events 8_000 -> 9_000", POL, "max_events=8_000", "max_events=9_000"),
    ("CAN age 24h -> 48h", POL, "max_age_seconds=24 * 3600", "max_age_seconds=48 * 3600"),
    ("CAN strict > -> >=", WF, "event_count > CONTINUE_AS_NEW", "event_count >= CONTINUE_AS_NEW"),
    (
        "MODEL_RETRY attempts 3 -> 4",
        POL,
        "maximum_interval_seconds=20,\n        maximum_attempts=3,",
        "maximum_interval_seconds=20,\n        maximum_attempts=4,",
    ),
    ("task queue continuum.sandbox removed", POL, '    "continuum.sandbox",\n', ""),
    ("priority interactive 80 -> 60", POL, '"interactive": 80', '"interactive": 60'),
    (
        "model_call start_to_close 120 -> 90 [ADR-0007]",
        POL,
        '"model_call": ActivityPolicy(\n        retry_policy="MODEL_RETRY",\n'
        "        start_to_close_timeout_seconds=120,",
        '"model_call": ActivityPolicy(\n        retry_policy="MODEL_RETRY",\n'
        "        start_to_close_timeout_seconds=90,",
    ),
    (
        "long_running heartbeat 30 -> None",
        POL,
        "heartbeat_timeout_seconds=30,",
        "heartbeat_timeout_seconds=None,",
    ),
    (
        "tool_call retry class -> IO_RETRY",
        POL,
        'retry_policy="SIDE_EFFECT_RETRY"',
        'retry_policy="IO_RETRY"',
    ),
    (
        "workflow imports random",
        WF,
        "from __future__ import annotations\n",
        "from __future__ import annotations\nimport random  # noqa\n",
    ),
    (
        "workflow calls time.time() via local import",
        WF,
        "def validate_workflow_request(request: WorkflowRequest) -> None:\n",
        "def validate_workflow_request(request: WorkflowRequest) -> None:\n"
        "    import time\n    _ = time.time()\n",
    ),
    (
        "preview_only_required True",
        POL,
        "preview_only_required=False",
        "preview_only_required=True",
    ),
    ("rollback_supported False", POL, "rollback_supported=True", "rollback_supported=False"),
]


def run_tests(root: Path) -> tuple[int, str]:
    code = (
        "import sys, unittest\n"
        f"skip = {SERVER_TESTS!r}\n"
        "suite = unittest.defaultTestLoader.discover('tests/temporal', pattern='test_*.py')\n"
        "def flat(s):\n"
        "    for t in s:\n"
        "        yield from (flat(t) if isinstance(t, unittest.TestSuite) else [t])\n"
        "kept = unittest.TestSuite(t for t in flat(suite) if t._testMethodName not in skip)\n"
        "r = unittest.TextTestRunner(verbosity=0, stream=open('/dev/null','w')).run(kept)\n"
        "print(f'ran={r.testsRun} fail={len(r.failures)} err={len(r.errors)}')\n"
        "sys.exit(0 if r.wasSuccessful() else 1)\n"
    )
    p = subprocess.run([PY, "-c", code], cwd=root, capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip().splitlines()[-1]


def main() -> None:
    print("baseline", *run_tests(REPO))
    for name, rel, old, new in PROBES:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            shutil.copytree(
                REPO, root, ignore=shutil.ignore_patterns(".venv", ".git", "node_modules")
            )
            f = root / rel
            src = f.read_text()
            assert src.count(old) == 1, f"{name}: needle count {src.count(old)}"
            f.write_text(src.replace(old, new))
            rc, line = run_tests(root)
            print(f"{'CAUGHT' if rc else 'MISSED'}  {name:48s} {line}")


if __name__ == "__main__":
    main()
