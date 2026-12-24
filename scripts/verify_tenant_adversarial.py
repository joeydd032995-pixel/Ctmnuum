"""Adversarial cross-workspace campaign (FND-DB-G4). [DERIVED] from the gate text.

    python -m scripts.verify_tenant_adversarial              # the campaign
    python -m scripts.verify_tenant_adversarial --self-test  # plus sabotage runs

Seeds eight tenants into a scratch database built from the derived core schema,
then, as ``continuum_app``, has every tenant attack every other one on every
tenant table with every attack below. Each counted attempt is a distinct
(attacker, victim, table, attack) tuple: the total is not padded by repetition.
An attempt is a leak if it returns, changes or creates anything belonging to the
victim, and an error other than a recognised refusal is a failure, never a pass.

What it does NOT cover: ``app.workspace_id`` is chosen by the client, so anyone
able to run arbitrary SQL as ``continuum_app`` can select any tenant. Row level
security assumes the application sets the context from an authenticated request.
"""

from __future__ import annotations

import argparse
import os
import re
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from scripts.verify_tenant_isolation import (
    INTEGRATION,
    SCHEMA,
    SEED,
    create_database,
    drop_database,
    psql,
)

CAMPAIGN = INTEGRATION.parent / "security" / "tenant_adversarial.sql"
MINIMUM_ATTEMPTS = 10_000
TENANT_SUFFIXES = ("c1", "c2", "c3", "c4", "c5", "c6", "c7", "c8")
_SEED_TENANTS = re.compile(r"FOREACH ws IN ARRAY ARRAY\[.*?\] LOOP", re.DOTALL)
_SUMMARY = re.compile(r"ADVERSARIAL attempts=(\d+) leaks=(\d+) unexpected=(\d+)")


@dataclass(frozen=True, slots=True)
class Result:
    attempts: int
    leaks: int
    unexpected: int
    output: str


def seed_sql() -> str:
    """The two-tenant isolation fixture, widened to one row set per suffix."""

    tenants = ", ".join(f"'00000000-0000-0000-0000-0000000000{s}'::uuid" for s in TENANT_SUFFIXES)
    widened, count = _SEED_TENANTS.subn(
        f"FOREACH ws IN ARRAY ARRAY[{tenants}] LOOP",
        SEED.read_text(encoding="utf-8"),
    )
    if count != 1:
        raise SystemExit("seed file changed shape: tenant loop not found exactly once")
    return widened


def run_campaign(database: str, sabotage: str = "") -> Result:
    """Run inside one transaction that is always rolled back, sabotage included."""

    completed = psql(database, "-v", f"sabotage={sabotage}", "-f", str(CAMPAIGN), check=False)
    output = completed.stderr + completed.stdout
    match = _SUMMARY.search(output)
    if completed.returncode != 0 or match is None:
        raise SystemExit(f"campaign did not complete:\n{output[-4000:]}")
    attempts, leaks, unexpected = (int(g) for g in match.groups())
    return Result(attempts, leaks, unexpected, output)


SABOTAGE: tuple[tuple[str, str], ...] = (
    ("permissive SELECT policy", "CREATE POLICY x ON continuum.memories FOR SELECT USING (true)"),
    ("WITH CHECK (true)", "ALTER POLICY runs_tenant_isolation ON continuum.runs WITH CHECK (true)"),
    ("RLS disabled on events", "ALTER TABLE continuum.events DISABLE ROW LEVEL SECURITY"),
    ("application role given BYPASSRLS", "ALTER ROLE continuum_app BYPASSRLS"),
)


def main() -> int:
    parser = argparse.ArgumentParser(description="FND-DB-G4 adversarial campaign")
    parser.add_argument("--self-test", action="store_true", help="prove the campaign can fail")
    args = parser.parse_args()

    database = f"ta_{os.getpid()}_{uuid.uuid4().hex[:6]}"
    failures: list[str] = []
    try:
        create_database(database)
        psql(database, "-f", str(SCHEMA), "-o", os.devnull)
        with tempfile.TemporaryDirectory() as tmp:
            seed = Path(tmp) / "seed.sql"
            seed.write_text(seed_sql(), encoding="utf-8")
            psql(database, "-f", str(seed))

        result = run_campaign(database)
        for line in result.output.splitlines():
            if "ADVERSARIAL" in line:
                print(line.split("NOTICE:", 1)[-1].strip())
        if result.leaks or result.unexpected:
            failures.append(f"{result.leaks} leak(s), {result.unexpected} unexpected outcome(s)")
        if result.attempts < MINIMUM_ATTEMPTS:
            failures.append(f"only {result.attempts} attempts; the gate needs {MINIMUM_ATTEMPTS}")

        if args.self_test and not failures:
            for name, sql in SABOTAGE:
                broken = run_campaign(database, sql)
                caught = broken.leaks > 0
                print(f"  [{'caught' if caught else 'MISSED'}] {name}: leaks={broken.leaks}")
                if not caught:
                    failures.append(f"sabotage not detected: {name}")
            again = run_campaign(database)
            if again.leaks or again.unexpected:
                failures.append("sabotage was not rolled back")
    finally:
        drop_database(database)

    for failure in failures:
        print(f"FAILED: {failure}")
    if failures:
        return 1
    print("adversarial campaign passed: zero cross-workspace leaks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
