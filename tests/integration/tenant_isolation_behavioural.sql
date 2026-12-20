-- Behavioural tenant-isolation checks (WP-03.2). Runs AS continuum_app.
--
-- Requires tenant_isolation_seed.sql to have been applied (two workspaces, C and
-- D, with rows in every tenant table). Superusers bypass RLS entirely, FORCE
-- included, so nothing here is evaluated as a superuser: every assertion
-- drops to continuum_app, the NOLOGIN NOBYPASSRLS role the application uses.
--
-- Failures are prefixed "BEHAVIOURAL:".
--
-- Cross-tenant UPDATE and DELETE need the privilege to be attempted at all.
-- continuum_app deliberately holds no DELETE anywhere (ADR-0003) and no UPDATE
-- on some tables, so a bare attempt would fail on the missing privilege and
-- prove nothing about the policy. The privileges are therefore granted INSIDE a
-- transaction that is rolled back, which exercises the policy and leaves the
-- real grants untouched.
\set ON_ERROR_STOP on
\ir tenant_isolation_inventory.sql

-- 0. Missing context, from a session that has never set one --------------------
-- (Must run before anything calls set_config in this session.)
DO $$
DECLARE
    r record; seen bigint; arr text[][];
BEGIN
    SELECT array_agg(ARRAY[table_name, tenant_column]) INTO arr FROM tenant_inventory;
    SET LOCAL ROLE continuum_app;
    IF current_setting('app.workspace_id', true) IS NOT NULL
       AND current_setting('app.workspace_id', true) <> '' THEN
        RAISE EXCEPTION 'BEHAVIOURAL: test precondition: app.workspace_id already set in this session';
    END IF;
    FOR i IN 1 .. array_length(arr, 1) LOOP
        EXECUTE format('SELECT count(*) FROM continuum.%I', arr[i][1]) INTO seen;
        IF seen <> 0 THEN
            RAISE EXCEPTION 'BEHAVIOURAL: % exposed % row(s) with no workspace context ever set',
                arr[i][1], seen;
        END IF;
    END LOOP;
END
$$;

-- 1. Per-table, per-operation isolation ----------------------------------------
BEGIN;
GRANT SELECT, INSERT, UPDATE, DELETE ON
    continuum.workspace_members, continuum.runs, continuum.agents,
    continuum.agent_versions, continuum.model_metrics, continuum.evidence,
    continuum.claims, continuum.claim_evidence, continuum.memories,
    continuum.memory_embeddings, continuum.memory_edges, continuum.failures,
    continuum.tools, continuum.tool_versions, continuum.tool_executions,
    continuum.evaluations, continuum.evaluation_results, continuum.mutations,
    continuum.mutation_evaluations, continuum.artifacts, continuum.cost_events,
    continuum.events, continuum.workspaces
TO continuum_app;

DO $$
DECLARE
    c constant uuid := '00000000-0000-0000-0000-0000000000cc';
    d constant uuid := '00000000-0000-0000-0000-0000000000dd';
    arr text[][];
    t text; col text;
    own bigint; total bigint; other bigint; affected bigint;
    checks integer := 0;
    ins text;
    passed_policy boolean;
    detail text;
BEGIN
    SELECT array_agg(ARRAY[table_name, tenant_column] ORDER BY table_name) INTO arr FROM tenant_inventory;
    SET LOCAL ROLE continuum_app;

    FOR i IN 1 .. array_length(arr, 1) LOOP
        t := arr[i][1]; col := arr[i][2];
        -- A BEFORE INSERT trigger on events rejects a row with no event_type
        -- before the policy is ever consulted, which would hide the policy
        -- behind an unrelated error. Give events a row that passes its trigger
        -- so the only thing left to refuse it is row level security.
        ins := CASE WHEN t = 'events' THEN
            'INSERT INTO continuum.events (event_id, workspace_id, event_type, schema_version, '
            || 'aggregate_type, aggregate_id, actor_type, payload, event_hash, occurred_at) '
            || 'VALUES (gen_random_uuid(), $1, ''TenantIsolationEvent'', 1, ''workspace'', $1, '
            || '''system'', ''{}''::jsonb, repeat(''0'', 64), now())'
          ELSE format('INSERT INTO continuum.%I (%I) VALUES ($1)', t, col) END;

        -- ---- as tenant C ----
        PERFORM set_config('app.workspace_id', c::text, true);

        EXECUTE format('SELECT count(*) FROM continuum.%I WHERE %I = $1', t, col) INTO own USING c;
        IF own = 0 THEN
            RAISE EXCEPTION 'BEHAVIOURAL: % tenant C cannot see its own rows; policy too strict or fixtures missing', t;
        END IF;
        EXECUTE format('SELECT count(*) FROM continuum.%I', t) INTO total;
        EXECUTE format('SELECT count(*) FROM continuum.%I WHERE %I = $1', t, col) INTO other USING d;
        IF other <> 0 OR total <> own THEN
            RAISE EXCEPTION 'BEHAVIOURAL: % cross-tenant SELECT: C sees % row(s) of D and % outside its own',
                t, other, total - own;
        END IF;
        checks := checks + 1;

        EXECUTE format('UPDATE continuum.%I SET %I = %I WHERE %I <> $1', t, col, col, col) USING c;
        GET DIAGNOSTICS affected = ROW_COUNT;
        IF affected <> 0 THEN
            RAISE EXCEPTION 'BEHAVIOURAL: % cross-tenant UPDATE touched % row(s)', t, affected;
        END IF;
        checks := checks + 1;

        -- Re-homing: moving one of the tenant's OWN rows into another workspace is
        -- also a cross-tenant write. It is the UPDATE the SELECT policy cannot
        -- stop, because the row is visible; only WITH CHECK on the new row can.
        -- (events refuses every UPDATE with its append-only trigger, which fires
        -- before the policy, so that message is the expected refusal there.)
        passed_policy := false; detail := NULL;
        BEGIN
            EXECUTE format('UPDATE continuum.%I SET %I = $2 WHERE %I = $1', t, col, col) USING c, d;
            GET DIAGNOSTICS affected = ROW_COUNT;
            -- Zero rows is a refusal too: with no UPDATE policy the rows are
            -- simply not updatable, and PostgreSQL says nothing.
            passed_policy := affected > 0; detail := affected || ' row(s) moved';
        EXCEPTION
            WHEN insufficient_privilege THEN
                IF sqlerrm NOT LIKE '%row-level security%' THEN
                    RAISE EXCEPTION 'BEHAVIOURAL: % re-homing UPDATE refused for the wrong reason: %', t, sqlerrm;
                END IF;
            WHEN OTHERS THEN
                IF NOT (t = 'events' AND sqlerrm LIKE '%append-only%') THEN
                    passed_policy := true; detail := sqlerrm;
                END IF;
        END;
        IF passed_policy THEN
            RAISE EXCEPTION 'BEHAVIOURAL: % cross-tenant UPDATE re-homing passed row level security (%)', t, detail;
        END IF;
        checks := checks + 1;

        EXECUTE format('DELETE FROM continuum.%I WHERE %I <> $1', t, col) USING c;
        GET DIAGNOSTICS affected = ROW_COUNT;
        IF affected <> 0 THEN
            RAISE EXCEPTION 'BEHAVIOURAL: % cross-tenant DELETE removed % row(s)', t, affected;
        END IF;
        checks := checks + 1;

        -- Cross-tenant INSERT must be refused by the policy itself. PostgreSQL
        -- evaluates WITH CHECK before NOT NULL / CHECK constraints, so a row
        -- carrying only the tenant column is enough to reach it. Any OTHER
        -- outcome -- success, or a failure from a later constraint -- means the
        -- policy let the row through.
        passed_policy := false; detail := NULL;
        BEGIN
            EXECUTE ins USING d;
            passed_policy := true; detail := 'accepted';
        EXCEPTION
            WHEN insufficient_privilege THEN
                IF sqlerrm NOT LIKE '%row-level security%' THEN
                    RAISE EXCEPTION 'BEHAVIOURAL: % cross-tenant INSERT refused for the wrong reason: %', t, sqlerrm;
                END IF;
            WHEN OTHERS THEN
                passed_policy := true; detail := sqlerrm;
        END;
        IF passed_policy THEN
            RAISE EXCEPTION 'BEHAVIOURAL: % cross-tenant INSERT passed row level security (%)', t, detail;
        END IF;
        checks := checks + 1;

        -- The same insert for the tenant's OWN workspace must get past the policy.
        BEGIN
            EXECUTE ins USING c;
        EXCEPTION WHEN OTHERS THEN
            IF sqlerrm LIKE '%row-level security%' THEN
                RAISE EXCEPTION 'BEHAVIOURAL: % own-tenant INSERT rejected by the policy: %', t, sqlerrm;
            END IF;
        END;
        checks := checks + 1;

        -- ---- missing context: fail closed ----
        PERFORM set_config('app.workspace_id', '', true);
        EXECUTE format('SELECT count(*) FROM continuum.%I', t) INTO total;
        IF total <> 0 THEN
            RAISE EXCEPTION 'BEHAVIOURAL: % exposed % row(s) with an empty workspace context', t, total;
        END IF;
        passed_policy := false; detail := NULL;
        BEGIN
            EXECUTE ins USING c;
            passed_policy := true; detail := 'accepted';
        EXCEPTION
            WHEN insufficient_privilege THEN NULL;
            WHEN OTHERS THEN passed_policy := true; detail := sqlerrm;
        END;
        IF passed_policy THEN
            RAISE EXCEPTION 'BEHAVIOURAL: % INSERT passed row level security with an empty workspace context (%)', t, detail;
        END IF;
        checks := checks + 1;

        -- ---- invalid context: an error or no rows, never rows ----
        PERFORM set_config('app.workspace_id', 'not-a-uuid', true);
        BEGIN
            EXECUTE format('SELECT count(*) FROM continuum.%I', t) INTO total;
            IF total <> 0 THEN
                RAISE EXCEPTION 'BEHAVIOURAL: % exposed % row(s) with an invalid workspace context', t, total;
            END IF;
        EXCEPTION WHEN invalid_text_representation THEN NULL;
        END;
        passed_policy := false; detail := NULL;
        BEGIN
            EXECUTE ins USING c;
            passed_policy := true; detail := 'accepted';
        EXCEPTION
            WHEN insufficient_privilege OR invalid_text_representation THEN NULL;
            WHEN OTHERS THEN passed_policy := true; detail := sqlerrm;
        END;
        IF passed_policy THEN
            RAISE EXCEPTION 'BEHAVIOURAL: % INSERT passed row level security with an invalid workspace context (%)', t, detail;
        END IF;
        checks := checks + 1;
    END LOOP;

    RAISE NOTICE 'BEHAVIOURAL tables OK: % tables, % checks (select/update/delete/insert/own-insert/missing/invalid)',
        array_length(arr, 1), checks;
END
$$;
ROLLBACK;

-- 2. The workspaces root, on its own -------------------------------------------
-- Its predicate is on `id`, not workspace_id, and it is read-only to the app.
DO $$
DECLARE
    c constant uuid := '00000000-0000-0000-0000-0000000000cc';
    d constant uuid := '00000000-0000-0000-0000-0000000000dd';
    seen bigint;
BEGIN
    SET LOCAL ROLE continuum_app;
    PERFORM set_config('app.workspace_id', c::text, true);
    SELECT count(*) INTO seen FROM continuum.workspaces;
    IF seen <> 1 THEN
        RAISE EXCEPTION 'BEHAVIOURAL: workspaces root: tenant C sees % workspace row(s), expected exactly its own', seen;
    END IF;
    SELECT count(*) INTO seen FROM continuum.workspaces WHERE id = d;
    IF seen <> 0 THEN
        RAISE EXCEPTION 'BEHAVIOURAL: workspaces root: tenant C can see tenant D';
    END IF;
    BEGIN
        INSERT INTO continuum.workspaces (id, name) VALUES (gen_random_uuid(), 'rogue');
        RAISE EXCEPTION 'BEHAVIOURAL: workspaces root: application role created a tenant';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    RAISE NOTICE 'BEHAVIOURAL workspaces root OK';
END
$$;

-- 3. Context does not outlive its transaction ------------------------------------
-- set_config(..., true) is transaction-local. A pooled connection that kept the
-- previous request's tenant would be a cross-tenant leak, so check both exits.
\set leak_check 'DO $chk$ DECLARE n text; seen bigint; names text[]; BEGIN SELECT array_agg(table_name) INTO names FROM tenant_inventory; SET LOCAL ROLE continuum_app; IF coalesce(current_setting(''app.workspace_id'', true), '''') <> '''' THEN RAISE EXCEPTION ''BEHAVIOURAL: workspace context survived the transaction: %'', current_setting(''app.workspace_id'', true); END IF; FOREACH n IN ARRAY names LOOP EXECUTE format(''SELECT count(*) FROM continuum.%I'', n) INTO seen; IF seen <> 0 THEN RAISE EXCEPTION ''BEHAVIOURAL: % exposed % row(s) after the context transaction ended'', n, seen; END IF; END LOOP; END $chk$;'

BEGIN;
SET LOCAL ROLE continuum_app;
DO $$ BEGIN PERFORM set_config('app.workspace_id', '00000000-0000-0000-0000-0000000000cc', true); END $$;
DO $$ BEGIN
    IF (SELECT count(*) FROM continuum.memories) = 0 THEN
        RAISE EXCEPTION 'BEHAVIOURAL: test precondition: tenant context did not take effect';
    END IF;
END $$;
COMMIT;
:leak_check

BEGIN;
SET LOCAL ROLE continuum_app;
DO $$ BEGIN PERFORM set_config('app.workspace_id', '00000000-0000-0000-0000-0000000000cc', true); END $$;
ROLLBACK;
:leak_check

DO $$ BEGIN RAISE NOTICE 'BEHAVIOURAL context reset OK (after COMMIT and after ROLLBACK)'; END $$;
