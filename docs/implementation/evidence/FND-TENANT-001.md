# Evidence — FND-TENANT-001

Work package: complete tenant-isolation verification of the derived core schema
(post-audit plan WP-03, audit finding T-04).

## Problem as found

Isolation was asserted behaviourally on **one table** (`memories`, assertion 23).
The audit showed that an extra permissive policy on `events`, `claims`,
`tool_executions`, `artifacts`, `workspace_members`, `evidence`, or a `USING (true)`
on the `workspaces` root, left every existing assertion green while a tenant could
read another's rows (probe output in the audit's `sql_probes.sh`).

## What was added (all tests; the derived schema is unchanged)

| File | Purpose |
|---|---|
| `tests/integration/tenant_isolation_inventory.sql` | Written inventory: 22 tenant tables + `workspaces` root; 3 registered non-tenant tables (`users`, `models`, `event_schemas`) |
| `tests/integration/tenant_isolation_seed.sql` | Two tenants (C, D), a row in every tenant table each |
| `tests/integration/tenant_isolation_structural.sql` | Catalog inspection |
| `tests/integration/tenant_isolation_behavioural.sql` | Behaviour as `continuum_app` |
| `scripts/verify_tenant_isolation.py` | Runs both phases; `--mutations` applies 20 corruptions to fresh databases |
| `.github/workflows/derived-core-schema.yml` | New CI step |
| `docs/implementation/requirements.json` | `CONT-V12-TENANT-001` (statement reproduced `[V12]` in the derived artifact §5) |

The audit named nine tables. The schema's own tenant list is 22 plus the root, so
all **23** are registered; testing nine would have left fourteen unexamined.

## Reproducible command and environment

```
python -m scripts.verify_tenant_isolation --mutations
```

PostgreSQL 18.6 (`pgvector/pgvector:0.8.6-pg18-trixie`, pgvector 0.8.6), local
container, superuser connection via `PG*` variables. The script builds scratch
databases and drops them.

Unmutated result (local):

- structural: 23 tenant tables, one canonical policy each, RLS forced, helper
  fail-closed, no PUBLIC grants, no RLS-bypassing view
- behavioural: 23 tables, 184 checks (select / update / delete / insert /
  own-insert / re-homing / missing / invalid), workspaces root, and context reset
  after COMMIT and after ROLLBACK

## Mutation results (20, each applied alone to a fresh database)

Every corruption behaved as declared. Two columns, because a phase is not credited
with a catch it did not make: "accepted" is a declared outcome, not a gap.

| Corruption | Structural | Behavioural |
|---|---|---|
| extra permissive `FOR SELECT USING (true)` on `memories` | rejects | rejects (no-context probe) |
| extra SELECT policy opening only once a context is set | rejects | rejects (cross-tenant SELECT) |
| `events` policy replaced by `USING (true) WITH CHECK (true)` | rejects | rejects |
| tautology `workspace_id = workspace_id` on `claims` | rejects | rejects |
| `WITH CHECK (true)` only, on `runs` | rejects | rejects (cross-tenant INSERT) |
| `workspaces` root `USING (true)` | rejects | rejects |
| `workspaces` root policy dropped | rejects | rejects (too strict) |
| `NO FORCE ROW LEVEL SECURITY` | rejects | **accepts** |
| `DISABLE ROW LEVEL SECURITY` | rejects | rejects |
| fail-open context helper | rejects | rejects |
| invalid context mapped to a tenant | rejects | rejects |
| policy restricted to another role | rejects | rejects |
| policy narrowed to `FOR SELECT` | rejects | rejects (own insert refused) |
| extra permissive `FOR UPDATE USING (true)` | rejects | **accepts** |
| extra permissive `FOR DELETE USING (true)` | rejects | **accepts** |
| legacy `OR workspace_id IS NULL` disjunct | rejects | **accepts** |
| new tenant table, not registered | rejects | **accepts** |
| new table of unknown kind | rejects | **accepts** |
| view over a tenant table readable by the app role | rejects | **accepts** |
| `GRANT SELECT ... TO PUBLIC` on a tenant table | rejects | **accepts** |

Why the "accepts" are honest, each measured rather than assumed:

- `NO FORCE`: the application role is not the table owner, so RLS still applies
  to it. FORCE protects against the owner; only the catalog shows it is missing.
- Extra **UPDATE-only** or **DELETE-only** permissive policy: **not exploitable** while
  the SELECT policy is intact. An UPDATE or DELETE with a `WHERE` must read the
  row, so the SELECT policy hides other tenants' rows, and an UPDATE's new row
  must still satisfy the SELECT policy, so a row cannot be moved to another
  tenant either (checked by hand: `new row violates row-level security policy`).
  It is policy drift, so the structural phase rejects it, but the behavioural
  phase correctly finds nothing to exploit.
- Unregistered tables, views and PUBLIC grants cannot be seen by a test driven
  from the inventory; that is why the inventory comparison exists.

### Sabotage (tests that can fail)

1. Changing the reset test to set the context session-wide (`is_local = false`)
   made the behavioural phase fail with `workspace context survived the transaction`.
2. Disabling the structural "exactly one policy" check made five mutations fail
   the harness, one of them fully **accepted** (`workspaces` root policy dropped).
   Check restored; harness green again.
3. Along the way the harness itself caught four of my own mistakes: expecting the
   wrong first diagnostic for `USING (true)`, treating a zero-row UPDATE as
   success, and two corruptions I had assumed were exploitable and were not.

## Findings (not fixed here)

- `continuum.artifacts_due_for_expiry` reads `artifacts` with its **owner's**
  rights, which bypass RLS, and is not `security_invoker`. Nobody but the owner
  can read it today, so it is not a leak. It becomes one with a single `GRANT`.
  The structural phase now fails if that grant is made. The view itself was not
  changed: that is a schema decision for the production-schema package.
- The two `SECURITY DEFINER` functions on `events` run with definer rights. These
  tests exercise them only through inserts; their bodies were not audited here.

## Not covered (and where it belongs)

- **The v1.2 hard gate — zero cross-workspace access across 10,000+ attempts — is
  not met.** This package runs a few hundred deterministic checks against a
  derived schema, not an adversarial campaign against the production database.
  That gate is `FND-DB-001`'s and remains PENDING there.
- Connection pooling in a real service (a pooler that reuses a session) is not
  exercised; only transaction-local context reset is.
- `FND-TENANT-G5` is **PASS** on the CI evidence below.

## CI evidence (G5)

Workflow "Derived Core Schema", job `verify-derived-schema` (both matrix legs),
step "Verify tenant isolation (structural, behavioural, mutations)", PR #15 head
`9b2e08e`, step conclusion `success`. Lines quoted from the job log:

```
tenant isolation, unmutated schema:
  structural: PASS
    STRUCTURAL OK: 23 tenant tables, one canonical policy each, RLS forced, helper fail-closed, no PUBLIC grants, no RLS-bypassing view
  behavioural: PASS
    BEHAVIOURAL tables OK: 23 tables, 184 checks (select/update/delete/insert/own-insert/missing/invalid)
    BEHAVIOURAL workspaces root OK
    BEHAVIOURAL context reset OK (after COMMIT and after ROLLBACK)
mutations (20):
  [caught as declared] ... (20 lines, none "NOT CAUGHT")
tenant isolation verified and every mutation behaved as declared
```

The same log also holds `BEHAVIOURAL: memories exposed 2 row(s) with no workspace
context ever set` and `BEHAVIOURAL: memories cross-tenant SELECT: C sees 1 row(s)
of D...`. These are the expected failures of mutated schemas, not of the real one.
