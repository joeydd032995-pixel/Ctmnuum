"""Tenant-isolation verifier and mutation harness (WP-03).

    python -m scripts.verify_tenant_isolation            # structural + behavioural
    python -m scripts.verify_tenant_isolation --mutations

Connection comes from the standard PG* environment variables. It needs a role
that can create databases and apply the schema (a superuser in CI).

Without --mutations it builds one scratch database from the derived schema plus
the two-tenant fixtures and runs both phases against it.

With --mutations it also builds a template, then for each corruption creates a
fresh database from that template, applies exactly one corruption, and runs the
real SQL phases. A mutation passes only when each phase gives the outcome
declared for it: rejected with the named diagnostic, or (where declared) accepted.
Declaring "accepted" is deliberate and honest: it records which defence is the
one that catches a corruption, so a phase is never credited with a catch it did
not make.

Scratch databases are dropped afterwards. The event store is append-only, so
fixtures cannot be removed from a database that is kept.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "docs/spec/continuum_v1.2_core_schema.derived.sql"
INTEGRATION = ROOT / "tests/integration"
SEED = INTEGRATION / "tenant_isolation_seed.sql"
STRUCTURAL = INTEGRATION / "tenant_isolation_structural.sql"
BEHAVIOURAL = INTEGRATION / "tenant_isolation_behavioural.sql"

CANONICAL = "tenant predicate is not the canonical one"
ONE_POLICY = "must have exactly one policy"
SHAPE = "unexpected policy shape"
HELPER_BODY = "current_workspace_id\\(\\) body changed"

_TENANT_PRED = "(workspace_id = (SELECT continuum.current_workspace_id()))"


@dataclass(frozen=True, slots=True)
class Mutation:
    """One corruption and the outcome each phase must give it.

    ``structural`` / ``behavioural`` are regexes the failing phase's output must
    match, or ``None`` when that phase is expected to ACCEPT the corruption.
    """

    name: str
    sql: str
    structural: str | None
    behavioural: str | None

    def __post_init__(self) -> None:
        if self.structural is None and self.behavioural is None:
            raise ValueError(f"{self.name}: a mutation that no phase rejects proves nothing")


MUTATIONS: tuple[Mutation, ...] = (
    Mutation(
        "additional permissive SELECT policy USING (true)",
        "CREATE POLICY extra_read ON continuum.memories FOR SELECT USING (true);",
        ONE_POLICY,
        # Caught first by the no-context probe: USING (true) exposes rows even
        # when no tenant is set, which is the earliest thing the phase checks.
        "memories exposed 2 row\\(s\\) with no workspace context",
    ),
    Mutation(
        "extra SELECT policy that opens only once SOME tenant context is set",
        "CREATE POLICY extra_read ON continuum.memories FOR SELECT"
        " USING ((SELECT continuum.current_workspace_id()) IS NOT NULL);",
        ONE_POLICY,
        # Invisible to the no-context probe, so this one has to be caught by the
        # genuine cross-tenant SELECT check.
        "memories cross-tenant SELECT",
    ),
    Mutation(
        "policy replaced by USING (true) WITH CHECK (true) on the event store",
        "DROP POLICY events_tenant_isolation ON continuum.events;"
        "CREATE POLICY events_tenant_isolation ON continuum.events"
        " USING (true) WITH CHECK (true);",
        CANONICAL,
        "events exposed 2 row\\(s\\) with no workspace context",
    ),
    Mutation(
        "tautology USING (workspace_id = workspace_id)",
        "DROP POLICY claims_tenant_isolation ON continuum.claims;"
        "CREATE POLICY claims_tenant_isolation ON continuum.claims"
        " USING (workspace_id = workspace_id) WITH CHECK (workspace_id = workspace_id);",
        CANONICAL,
        "claims exposed 2 row\\(s\\) with no workspace context",
    ),
    Mutation(
        "workspace predicate removed from WITH CHECK only",
        "ALTER POLICY runs_tenant_isolation ON continuum.runs WITH CHECK (true);",
        CANONICAL,
        "runs cross-tenant INSERT passed row level security",
    ),
    Mutation(
        "workspaces root policy replaced by USING (true)",
        "ALTER POLICY workspaces_tenant_isolation ON continuum.workspaces USING (true);",
        CANONICAL,
        "workspaces exposed 2 row\\(s\\) with no workspace context",
    ),
    Mutation(
        "workspaces root restriction removed (policy dropped)",
        "DROP POLICY workspaces_tenant_isolation ON continuum.workspaces;",
        ONE_POLICY,
        "workspaces tenant C cannot see its own rows",
    ),
    Mutation(
        "FORCE ROW LEVEL SECURITY removed",
        "ALTER TABLE continuum.tool_executions NO FORCE ROW LEVEL SECURITY;",
        "not both enabled and FORCED",
        # The application role is not the table owner, so RLS still applies to it
        # without FORCE. Only the structural phase can see this one, which is
        # exactly why both phases exist.
        None,
    ),
    Mutation(
        "ROW LEVEL SECURITY disabled",
        "ALTER TABLE continuum.memories DISABLE ROW LEVEL SECURITY;",
        "not both enabled and FORCED",
        "memories exposed 2 row\\(s\\) with no workspace context",
    ),
    Mutation(
        "fail-open context helper (missing context falls back to a tenant)",
        "CREATE OR REPLACE FUNCTION continuum.current_workspace_id() RETURNS uuid"
        " LANGUAGE sql STABLE AS $f$ SELECT coalesce("
        "NULLIF(current_setting('app.workspace_id', true), '')::uuid,"
        " '00000000-0000-0000-0000-0000000000cc'::uuid) $f$;",
        HELPER_BODY,
        "with no workspace context ever set",
    ),
    Mutation(
        "invalid context swallowed and mapped to a tenant",
        "CREATE OR REPLACE FUNCTION continuum.current_workspace_id() RETURNS uuid"
        " LANGUAGE plpgsql STABLE AS $f$ BEGIN"
        " RETURN NULLIF(current_setting('app.workspace_id', true), '')::uuid;"
        " EXCEPTION WHEN invalid_text_representation THEN"
        " RETURN '00000000-0000-0000-0000-0000000000cc'::uuid; END $f$;",
        HELPER_BODY,
        "invalid workspace context",
    ),
    Mutation(
        "policy restricted to another role",
        "DROP POLICY memories_tenant_isolation ON continuum.memories;"
        "CREATE POLICY memories_tenant_isolation ON continuum.memories TO continuum_maintenance"
        f" USING {_TENANT_PRED} WITH CHECK {_TENANT_PRED};",
        SHAPE,
        "memories tenant C cannot see its own rows",
    ),
    Mutation(
        "policy narrowed to SELECT (writes silently lose their policy)",
        "DROP POLICY memories_tenant_isolation ON continuum.memories;"
        "CREATE POLICY memories_tenant_isolation ON continuum.memories FOR SELECT"
        f" USING {_TENANT_PRED};",
        SHAPE,
        "own-tenant INSERT rejected by the policy",
    ),
    Mutation(
        "extra permissive UPDATE policy USING (true)",
        "CREATE POLICY extra_update ON continuum.cost_events FOR UPDATE USING (true);",
        ONE_POLICY,
        # Not exploitable while the SELECT policy is intact: an UPDATE must read
        # the row, and the new row must still satisfy the SELECT policy, so an
        # UPDATE-only USING (true) cannot move a row to another tenant. Measured,
        # not assumed (see the evidence). Only the structural phase flags it.
        None,
    ),
    Mutation(
        "extra permissive DELETE policy USING (true)",
        "CREATE POLICY extra_delete ON continuum.failures FOR DELETE USING (true);",
        ONE_POLICY,
        # An extra DELETE-only policy does not expose another tenant's rows: a
        # DELETE ... WHERE must first SELECT them, and the SELECT policy still
        # hides them. Only the structural phase can see the extra policy.
        None,
    ),
    Mutation(
        "legacy `OR workspace_id IS NULL` disjunct (ADR-0006)",
        "ALTER POLICY agents_tenant_isolation ON continuum.agents"
        " USING (workspace_id = (SELECT continuum.current_workspace_id())"
        " OR workspace_id IS NULL);",
        CANONICAL,
        # workspace_id is NOT NULL, so the disjunct can never be true. It changes
        # nothing observable; only the structural phase can reject it.
        None,
    ),
    Mutation(
        "new tenant table added without registering it",
        "CREATE TABLE continuum.wp3_unregistered (id uuid, workspace_id uuid);",
        "not in the inventory",
        # The behavioural phase is driven BY the inventory, so it cannot see a table
        # nobody registered. That is the gap the inventory comparison closes.
        None,
    ),
    Mutation(
        "new table of unknown kind",
        "CREATE TABLE continuum.wp3_unclassified (x integer);",
        "unclassified table",
        None,
    ),
    Mutation(
        "RLS-bypassing view readable by the application role",
        "GRANT SELECT ON continuum.artifacts_due_for_expiry TO continuum_app;",
        "bypasses RLS",
        # The behavioural phase queries tables, not views.
        None,
    ),
    Mutation(
        "privileges on a tenant table granted to PUBLIC",
        "GRANT SELECT ON continuum.runs TO PUBLIC;",
        "privileges granted to PUBLIC",
        None,
    ),
)


def _psql_env(database: str) -> dict[str, str]:
    env = dict(os.environ)
    env["PGDATABASE"] = database
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def psql(database: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", *args],
        env=_psql_env(database),
        capture_output=True,
        text=True,
        check=False,
    )
    if check and result.returncode != 0:
        raise SystemExit(f"psql failed against {database}:\n{result.stderr or result.stdout}")
    return result


def create_database(name: str, template: str | None = None) -> None:
    sql = f'CREATE DATABASE "{name}"' + (f' TEMPLATE "{template}"' if template else "")
    psql("postgres", "-c", sql)


def drop_database(name: str) -> None:
    psql("postgres", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)', check=False)


def build_fixture_database(name: str) -> None:
    create_database(name)
    psql(name, "-f", str(SCHEMA), "-o", os.devnull)
    psql(name, "-f", str(SEED))


def run_phase(database: str, script: Path) -> tuple[bool, str]:
    result = psql(database, "-f", str(script), check=False)
    return result.returncode == 0, result.stderr + result.stdout


def verify(database: str) -> list[str]:
    problems: list[str] = []
    for label, script in (("structural", STRUCTURAL), ("behavioural", BEHAVIOURAL)):
        ok, output = run_phase(database, script)
        print(f"  {label}: {'PASS' if ok else 'FAIL'}")
        for line in output.splitlines():
            if "OK" in line and "NOTICE" in line:
                print("    " + line.split("NOTICE:", 1)[-1].strip())
        if not ok:
            problems.append(f"{label} phase failed on the unmutated schema:\n{output}")
    return problems


def check_mutation(template: str, mutation: Mutation, index: int) -> list[str]:
    database = f"ti_mut_{os.getpid()}_{index}"
    drop_database(database)
    create_database(database, template=template)
    problems: list[str] = []
    try:
        psql(database, "-c", mutation.sql)
        for label, script, expected in (
            ("structural", STRUCTURAL, mutation.structural),
            ("behavioural", BEHAVIOURAL, mutation.behavioural),
        ):
            ok, output = run_phase(database, script)
            if expected is None:
                if not ok:
                    problems.append(
                        f"{label} rejected a corruption it was declared to accept:\n{output}"
                    )
            elif ok:
                problems.append(f"{label} ACCEPTED the corruption; it must reject /{expected}/")
            elif not re.search(expected, output):
                problems.append(
                    f"{label} rejected it for the wrong reason (wanted /{expected}/):\n{output}"
                )
    finally:
        drop_database(database)
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parser.add_argument("--mutations", action="store_true", help="also run the mutation harness")
    args = parser.parse_args()

    template = f"ti_template_{os.getpid()}_{uuid.uuid4().hex[:6]}"
    failures: list[str] = []
    try:
        print("tenant isolation, unmutated schema:")
        build_fixture_database(template)
        failures += verify(template)

        if args.mutations and not failures:
            print(f"mutations ({len(MUTATIONS)}):")
            for index, mutation in enumerate(MUTATIONS):
                problems = check_mutation(template, mutation, index)
                verdict = "caught as declared" if not problems else "NOT CAUGHT AS DECLARED"
                print(f"  [{verdict}] {mutation.name}")
                failures += [f"{mutation.name}: {p}" for p in problems]
    finally:
        drop_database(template)

    if failures:
        print("\nFAILED:", file=sys.stderr)
        for failure in failures:
            print(" - " + failure, file=sys.stderr)
        return 1
    print(
        "tenant isolation verified"
        + (" and every mutation behaved as declared" if args.mutations else "")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
