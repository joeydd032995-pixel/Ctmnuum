"""Build the requirement -> package -> gate -> evidence matrix from the registry."""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

root = Path(sys.argv[1])
impl = root / "docs/implementation"
reqs = json.loads((impl / "requirements.json").read_text())["requirements"]
wps = [json.loads(p.read_text()) for p in sorted((impl / "work-packages").glob("*.json"))]
phases = json.loads((impl / "phases.json").read_text())["phases"]

by_req: dict[str, list[str]] = defaultdict(list)
for wp in wps:
    for r in wp["source_requirements"]:
        by_req[r].append(wp["id"])

print("## Requirement coverage\n")
print("| Requirement | kind | packages citing | complete | gates (PASS/total) |")
print("|---|---|---|---|---|")
for r in reqs:
    ids = by_req.get(r["id"], [])
    comp = [w for w in wps if w["id"] in ids and w["status"] == "complete"]
    gates = [g for w in wps if w["id"] in ids for g in w["acceptance_gates"]]
    passed = sum(g["status"] == "PASS" for g in gates)
    print(f"| {r['id']} | {r['source_kind']} | {len(ids)} | {len(comp)} | {passed}/{len(gates)} |")

print("\n## Gates by status\n")
allg = [(w, g) for w in wps for g in w["acceptance_gates"]]
print(
    f"total package gates: {len(allg)}; PASS: {sum(g['status'] == 'PASS' for _, g in allg)}; "
    f"phase gates: {sum(len(p['acceptance_gates']) for p in phases)} (all PENDING: "
    f"{all(g['status'] == 'PENDING' for p in phases for g in p['acceptance_gates'])})"
)

generic = {"CONT-V12-GOV-001", "CONT-V12-GOV-003"}
only_generic = [w["id"] for w in wps if set(w["source_requirements"]) <= generic]
print(f"\npackages tracing ONLY to the generic GOV-001/GOV-003: {len(only_generic)}/{len(wps)}")
print("  " + ", ".join(only_generic))

print("\n## PASS gate evidence profile\n")
print("| Gate | evidence | exec test cited | external_ref | gate ID named in a cited .md |")
print("|---|---|---|---|---|")
for _w, g in allg:
    if g["status"] != "PASS":
        continue
    paths = [e["path"] for e in g["evidence"] if "path" in e]
    exts = [e["external_ref"] for e in g["evidence"] if "external_ref" in e]
    tests = [
        p
        for p in paths
        if re.search(r"(^tests/.*\.py$|verify\.sql$|check_.*\.py$|verify_.*\.py$)", p)
    ]
    named = any(
        g["id"] in (root / p).read_text(errors="ignore")
        for p in paths
        if p.endswith(".md") and (root / p).is_file()
    )
    print(
        f"| {g['id']} | {len(paths)}p/{len(exts)}x | {'yes' if tests else '**no**'} | "
        f"{', '.join(x.rsplit('/', 1)[-1] for x in exts) or '-'} | {'yes' if named else 'no'} |"
    )
