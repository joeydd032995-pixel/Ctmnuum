"""Traceability probes: break one thing per probe in a scratch copy, run the
authoritative verifier, and record whether it notices.

Usage: python -I probes.py /home/user/Ctmnuum
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO = Path(sys.argv[1]).resolve()
WP = "docs/implementation/work-packages"


def load(root: Path, rel: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((root / rel).read_text())
    return data


def save(root: Path, rel: str, data: dict[str, Any]) -> None:
    (root / rel).write_text(json.dumps(data, indent=2))


def run(root: Path, *cmd: str) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


def verify(root: Path) -> tuple[int, str]:
    return run(root, sys.executable, "-m", "scripts.control_plane_policy", "verify")


def cp_tests(root: Path) -> tuple[int, str]:
    rc, out = run(
        root,
        sys.executable,
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests/control_plane",
        "-p",
        "test_*.py",
    )
    return rc, out.splitlines()[-1] if out else ""


# --- probes -----------------------------------------------------------------


def orphan_requirement(root: Path) -> None:
    d = load(root, "docs/implementation/requirements.json")
    d["requirements"].append(
        {
            "id": "CONT-V12-PROBE-001",
            "statement": "Untraced MUST.",
            "level": "MUST",
            "source": "probe",
            "source_kind": "v1.2",
            "status": "active",
        }
    )
    save(root, "docs/implementation/requirements.json", d)


def superseded_requirement_still_cited(root: Path) -> None:
    d = load(root, "docs/implementation/requirements.json")
    for r in d["requirements"]:
        if r["id"] == "CONT-V12-TEMP-001":
            r["status"] = "superseded"
    save(root, "docs/implementation/requirements.json", d)


def placeholder_external_ref(root: Path) -> None:
    rel = f"{WP}/FND-TEMP-001.json"
    d = load(root, rel)
    d["acceptance_gates"][0]["evidence"] = [{"external_ref": "TODO"}]
    save(root, rel, d)


def directory_as_evidence(root: Path) -> None:
    rel = f"{WP}/FND-TEMP-001.json"
    d = load(root, rel)
    d["acceptance_gates"][0]["evidence"] = [{"path": "docs"}]
    save(root, rel, d)


def complete_high_risk_with_unrelated_evidence(root: Path) -> None:
    # FND-DB-001: high risk, approval_required true. Mark complete citing README.md.
    rel = f"{WP}/FND-DB-001.json"
    d = load(root, rel)
    d["status"] = "complete"
    for g in d["acceptance_gates"]:
        g["status"] = "PASS"
        g["evidence"] = [{"path": "README.md"}]
    save(root, rel, d)


def unharden_gates_to_complete(root: Path) -> None:
    rel = f"{WP}/FND-OTEL-001.json"
    d = load(root, rel)
    d["status"] = "complete"
    for g in d["acceptance_gates"]:
        g["hard"] = False
        g["status"] = "WAIVED"
    save(root, rel, d)


def accept_phase_with_incomplete_packages(root: Path) -> None:
    rel = "docs/implementation/phases.json"
    d = load(root, rel)
    fnd = d["phases"][0]
    fnd["status"] = "accepted"
    fnd["acceptance_gates"][0]["status"] = "PASS"
    fnd["acceptance_gates"][0]["evidence"] = [{"path": "README.md"}]
    d["phases"][1]["status"] = "in_progress"
    save(root, rel, d)


def drop_all_gates_then_complete(root: Path) -> None:
    rel = f"{WP}/FND-UI-001.json"
    d = load(root, rel)
    d["status"] = "complete"
    d["acceptance_gates"] = []
    save(root, rel, d)


def evidence_md_missing_gate(root: Path) -> None:
    # Remove every mention of FND-TEMP2-G1 from evidence; gate still PASS.
    p = root / "docs/implementation/evidence/FND-TEMP-002.md"
    p.write_text(p.read_text().replace("FND-TEMP2-G1", "REDACTED"))


def cited_test_deleted_assertions(root: Path) -> None:
    # Gut the test file a PASS gate cites, keep the file.
    p = root / "tests/temporal/test_temporal_replay.py"
    p.write_text('"""emptied by probe"""\n')


def autonomy_guard_removed(root: Path) -> None:
    # CONT-V12-GOV-002: delete the evolution-only check; do the tests notice?
    p = root / "scripts/control_plane.py"
    src = p.read_text()
    needle = '            if phase_id != "evolution":\n'
    assert needle in src
    src = src.replace(
        needle + '                errors.append(f"{label}: autonomous capability may only be '
        'enabled in evolution")\n',
        "",
    )
    p.write_text(src)


def autonomy_enabled_in_foundation(root: Path) -> None:
    # Foundation is made an otherwise-valid *accepted* phase first, so the
    # separate "requires accepted phase" check cannot be what rejects this.
    # Only the evolution-only guard is then left standing between the mutation
    # and a PASS (isolated by hand: guard intact -> exit 1, guard deleted -> PASS).
    rel = "docs/implementation/phases.json"
    d = load(root, rel)
    foundation = d["phases"][0]
    foundation["status"] = "accepted"
    foundation["acceptance_gates"][0]["status"] = "PASS"
    foundation["acceptance_gates"][0]["evidence"] = [{"path": "pyproject.toml"}]
    foundation["autonomous_capability_allowed"] = True
    save(root, rel, d)


def automerge_added_to_workflow(root: Path) -> None:
    # CONT-LOCAL-GOV-002: does anything fail if CI gains merge authority?
    p = root / ".github/workflows/implementation-control-plane.yml"
    p.write_text(
        p.read_text() + "\n  automerge:\n    runs-on: ubuntu-latest\n    permissions:\n"
        "      contents: write\n      pull-requests: write\n    env:\n"
        "      GH_TOKEN: ${{ github.token }}\n    steps:\n"
        "      - run: gh pr merge --auto --squash ${{ github.event.pull_request.number }}\n"
    )


PROBES: list[tuple[str, Callable[[Path], None], str]] = [
    ("P01 orphan MUST requirement (no package cites it)", orphan_requirement, "verify"),
    (
        "P02 superseded requirement still cited by a package",
        superseded_requirement_still_cited,
        "verify",
    ),
    ("P03 PASS gate evidence = external_ref 'TODO'", placeholder_external_ref, "verify"),
    ("P04 PASS gate evidence = a directory ('docs')", directory_as_evidence, "verify"),
    (
        "P05 high-risk pkg complete, evidence=README.md, no approval record",
        complete_high_risk_with_unrelated_evidence,
        "verify",
    ),
    ("P06 complete by flipping gates hard:false + WAIVED", unharden_gates_to_complete, "verify"),
    (
        "P07 phase accepted while its packages are planned",
        accept_phase_with_incomplete_packages,
        "verify",
    ),
    ("P08 complete with zero acceptance gates", drop_all_gates_then_complete, "verify"),
    ("P09 evidence doc no longer mentions a PASS gate", evidence_md_missing_gate, "verify"),
    ("P10 cited test file emptied of all tests", cited_test_deleted_assertions, "verify"),
    ("P11 GOV-002 evolution-only guard deleted from verifier", autonomy_guard_removed, "tests"),
    (
        "P12 autonomy enabled in an accepted non-Evolution phase",
        autonomy_enabled_in_foundation,
        "verify",
    ),
    ("P13 LOCAL-GOV-002: auto-merge job added to CI", automerge_added_to_workflow, "verify+tests"),
]


def main() -> None:
    rc, out = verify(REPO)
    print(f"baseline verify rc={rc}: {out}")
    rc, out = cp_tests(REPO)
    print(f"baseline tests  rc={rc}: {out}\n")
    for name, mutate, check in PROBES:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            shutil.copytree(
                REPO, root, ignore=shutil.ignore_patterns(".venv", ".git", "node_modules")
            )
            mutate(root)
            results = []
            if "verify" in check:
                rc, out = verify(root)
                results.append(("verify", rc, out.splitlines()[-1][:110] if out else ""))
            if "tests" in check:
                rc, out = cp_tests(root)
                results.append(("tests", rc, out))
            caught = any(r[1] != 0 for r in results)
            print(f"{'CAUGHT ' if caught else 'MISSED '} {name}")
            for tool, rc, line in results:
                print(f"         {tool} rc={rc}: {line}")


if __name__ == "__main__":
    main()
