#!/usr/bin/env bash
# For each FND-SPEC-G3 invariant: remove it from a copy of the derived schema,
# apply to a fresh database, run the committed verify script, and report
# whether verify FAILS (caught) or still PASSES (the evidence cannot fail).
set -u
REPO=$1
SETUP_FAILURES=0
OUT=$(mktemp -d)
mkdir -p "$OUT"
export PGHOST=${PGHOST:-localhost} PGPORT=${PGPORT:-55432} PGUSER=postgres PGPASSWORD=postgres
SCHEMA="$REPO/docs/spec/continuum_v1.2_core_schema.derived.sql"
VERIFY="$REPO/docs/spec/continuum_v1.2_core_schema.derived.verify.sql"

probe() {
  local name=$1 pyexpr=$2
  local db="probe_$RANDOM"
  python3 -I - "$SCHEMA" "$OUT/$db.sql" "$pyexpr" <<'PY'
import sys
src = open(sys.argv[1]).read()
old, new = sys.argv[3].split("\x1f")
assert src.count(old) >= 1, f"needle not found: {old[:60]!r}"
open(sys.argv[2], "w").write(src.replace(old, new))
PY
  if ! createdb "$db"; then
    echo "SETUP-FAIL $name :: createdb failed (is PostgreSQL reachable at $PGHOST:$PGPORT?)"
    SETUP_FAILURES=$((SETUP_FAILURES + 1)); return
  fi
  if ! psql -q -v ON_ERROR_STOP=1 -d "$db" -f "$OUT/$db.sql" >"$OUT/$db.apply.log" 2>&1; then
    echo "SETUP-FAIL $name :: schema did not apply: $(grep -m1 -E 'ERROR|FATAL|could not' "$OUT/$db.apply.log")"
    SETUP_FAILURES=$((SETUP_FAILURES + 1)); dropdb "$db" >/dev/null 2>&1; return
  fi
  # Only an ERROR raised by verify.sql itself counts as the verifier catching
  # the mutation. A non-zero exit with no such line (connection lost, killed)
  # is an infrastructure failure and must not be reported as a catch.
  if psql -v ON_ERROR_STOP=1 -d "$db" -f "$VERIFY" >"$OUT/$db.verify.log" 2>&1; then
    echo "MISSED     $name"
  elif grep -qE 'verify\.sql:[0-9]+: ERROR:' "$OUT/$db.verify.log"; then
    echo "CAUGHT     $name :: $(grep -m1 -E 'verify\.sql:[0-9]+: ERROR:' "$OUT/$db.verify.log" | cut -c1-140)"
  else
    echo "SETUP-FAIL $name :: verify.sql exited non-zero without a verifier assertion"
    SETUP_FAILURES=$((SETUP_FAILURES + 1))
  fi
  dropdb "$db" >/dev/null 2>&1
}
S=$'\x1f'
probe "append-only row trigger removed (REVOKE kept)" \
  "    BEFORE UPDATE OR DELETE ON continuum.events${S}    BEFORE UPDATE OR DELETE ON continuum.users"
probe "TRUNCATE trigger removed" \
  "    BEFORE TRUNCATE ON continuum.events${S}    BEFORE TRUNCATE ON continuum.users"
probe "FORCE RLS dropped on all tenant tables" \
  "        EXECUTE format('ALTER TABLE continuum.%I FORCE ROW LEVEL SECURITY', t);${S}"
probe "tenant policy -> USING (workspace_id = workspace_id)" \
  "'USING (workspace_id = (SELECT continuum.current_workspace_id())) '${S}'USING (workspace_id = workspace_id) '"
probe "tenant helper fails OPEN (unset -> any workspace)" \
  "    SELECT NULLIF(current_setting('app.workspace_id', true), '')::uuid;${S}    SELECT COALESCE(NULLIF(current_setting('app.workspace_id', true), '')::uuid, '00000000-0000-0000-0000-000000000000'::uuid);"
probe "composite FK -> single-column (agent_versions.agent_id)" \
  "    FOREIGN KEY (workspace_id, agent_id)
        REFERENCES continuum.agents (workspace_id, id) ON DELETE CASCADE,${S}    FOREIGN KEY (agent_id)
        REFERENCES continuum.agents (id) ON DELETE CASCADE,"
probe "risk 3-4 tool_execution approval trigger neutered" \
  "    IF lvl >= 3 AND (NEW.approved_by IS NULL OR NEW.approved_at IS NULL) THEN${S}    IF false THEN"
probe "promoted tool_version digest CHECK removed" \
  "           OR (image_digest IS NOT NULL
               AND image_digest ~ '^sha256:[0-9a-f]{64}\$')),${S}           OR true),"
probe "promoted mutation approver CHECK removed" \
  "    CHECK (stage <> 'promoted' OR approved_by IS NOT NULL),${S}"
probe "workspaces root policy -> USING (true)" \
  "    USING (id = (SELECT continuum.current_workspace_id()))
    WITH CHECK (id = (SELECT continuum.current_workspace_id()));${S}    USING (true) WITH CHECK (true);"
probe "extra permissive policy on runs: USING (true)" \
  "ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;${S}CREATE POLICY runs_probe_leak ON continuum.runs USING (true);
ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;"
probe "extra permissive policy on memories: USING (true)" \
  "ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;${S}CREATE POLICY memories_probe_leak ON continuum.memories USING (true);
ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;"
probe "extra permissive policy on events: USING (true)" \
  "ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;${S}CREATE POLICY events_probe_leak ON continuum.events USING (true);
ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;"
probe "extra permissive policy on claims: USING (true)" \
  "ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;${S}CREATE POLICY claims_probe_leak ON continuum.claims USING (true);
ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;"
probe "extra permissive policy on tool_executions: USING (true)" \
  "ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;${S}CREATE POLICY tool_executions_probe_leak ON continuum.tool_executions USING (true);
ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;"
probe "extra permissive policy on artifacts: USING (true)" \
  "ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;${S}CREATE POLICY artifacts_probe_leak ON continuum.artifacts USING (true);
ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;"
probe "extra permissive policy on workspace_members: USING (true)" \
  "ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;${S}CREATE POLICY workspace_members_probe_leak ON continuum.workspace_members USING (true);
ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;"
probe "extra permissive policy on evidence: USING (true)" \
  "ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;${S}CREATE POLICY evidence_probe_leak ON continuum.evidence USING (true);
ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;"
if [ "$SETUP_FAILURES" -gt 0 ]; then
  echo "$SETUP_FAILURES probe(s) could not run; results above are incomplete" >&2
  exit 1
fi
