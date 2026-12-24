# Evidence — FND-DB-001

PostgreSQL platform bootstrap, roles and tenant isolation.

## CI evidence

Pull request #22, head `a3b7553` merged into `ffb123f` (checkout `50f0612`), 2026-12-24.

**G1–G3** — workflow "Foundation DB Integration", job `postgres-18-bootstrap`
(job id `159055565479`). It applies `packages/continuum_db/sql/bootstrap.sql` to
`pgvector/pgvector:0.8.6-pg18-trixie`, then `tests/integration/database_bootstrap.sql`:

```
NOTICE:  BOOTSTRAP OK: PostgreSQL 18.6 (Debian 18.6-1.pgdg13+2), pgvector, roles, RLS context
```

The script raises on any failed assertion (`ON_ERROR_STOP`), so this last line is
reached only if all of them ran and passed: server version 18 or later and a working
pgvector operator (G1); three roles present without `BYPASSRLS`, and `continuum_app`
unable to act as any superuser or `BYPASSRLS` role (G2); the context helper returning
NULL when unset, not outliving `COMMIT`, and driving a real policy that fails closed,
restricts reads and refuses a cross-workspace insert (G3).

**G4** — workflow "Derived Core Schema", job `verify-derived-schema`
(job id `159055565523`), step "Adversarial cross-workspace campaign":

```
ADVERSARIAL attempts=15456 leaks=0 unexpected=0 tenants=8 tables=23 attacks=12
  [caught] permissive SELECT policy: leaks=336
  [caught] WITH CHECK (true): leaks=56
  [caught] RLS disabled on events: leaks=504
  [caught] application role given BYPASSRLS: leaks=11760
adversarial campaign passed: zero cross-workspace leaks
```

Each attempt is a distinct (attacker, victim, table, attack) tuple: 8 × 7 × 23 × 12.

## Failure modes reproduced (local, PostgreSQL 18.6, one corruption per fresh database)

| Corruption | Rejected with |
|---|---|
| `continuum_app` made superuser | `can act as an RLS-exempt role` |
| `continuum_app` granted a `BYPASSRLS` role | `can act as an RLS-exempt role: sneaky` |
| context helper falls back to a tenant | `must fail closed when unset` |
| probe policy `USING (true)` | `did not fail closed with no workspace context` |
| probe policy `WITH CHECK (true)` | `accepted a cross-workspace insert` |

## Limits

- **Client-chosen context.** `app.workspace_id` is set by the client. Arbitrary SQL as
  `continuum_app` can select any workspace; row level security relies on the
  application setting it from an authenticated request. The campaign does not test that.
- G4 runs against the derived core schema (authoritative per ADR-0012, not recovered
  v1.2 text), in a throwaway database. Production domain DDL is `FND-DB-DOMAIN`'s.
- "Provisioned" means the pinned CI image. No managed or production database exists.
- Concurrency and connection-pooler reuse are not exercised.

## Risk acceptance

Risk is high and `approval_required` is true. **No person reviewed this package.** It was
marked complete under the repository owner's standing instruction of 2026-12-24
("High/critical risk: document the decision in an ADR or evidence file and proceed if
verification passes. Do not request approval."). Independent verification by the second
agent had not been reported when this file was written.

## Independent verification and follow-up (2026-12-24)

After the merge, the verification agent (Cursor) reported **pass with notes** at `582882f`,
in the agents' coordination room. It was not a human review. Three of its findings were
reproduced on a fresh database and fixed in a follow-up:

| Finding | Before | After |
|---|---|---|
| Helper resolved `current_setting` through `search_path` | a planted `public.current_setting` chose the workspace | `pg_catalog.current_setting`; asserted by the bootstrap test |
| Insert assertion accepted any `insufficient_privilege` | passed with the `INSERT` grant removed | requires a row-level security refusal |
| Bootstrap could not be re-applied | `role "continuum_app" already exists` | idempotent; CI applies it twice |

The CI evidence above was taken at `a3b7553`. The merged head `582882f` changed only
registry and evidence files, and its own jobs printed the same lines:
`postgres-18-bootstrap` (`159056520739`) and `verify-derived-schema` (`159056521086`).
