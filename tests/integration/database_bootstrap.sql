\set ON_ERROR_STOP on

DO $$
BEGIN
    IF current_setting('server_version_num')::integer < 180000 THEN
        RAISE EXCEPTION 'PostgreSQL 18+ required, got %', current_setting('server_version');
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_extension
        WHERE extname = 'vector'
    ) THEN
        RAISE EXCEPTION 'pgvector extension is not installed';
    END IF;
END
$$;

DO $$
DECLARE
    role_name text;
    bypass boolean;
BEGIN
    FOREACH role_name IN ARRAY ARRAY[
        'continuum_app',
        'continuum_migration',
        'continuum_maintenance'
    ]
    LOOP
        SELECT rolbypassrls
        INTO bypass
        FROM pg_roles
        WHERE rolname = role_name;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'required role % is missing', role_name;
        END IF;

        IF bypass THEN
            RAISE EXCEPTION 'role % unexpectedly has BYPASSRLS', role_name;
        END IF;
    END LOOP;
END
$$;

DO $$
BEGIN
    IF continuum.current_workspace_id() IS NOT NULL THEN
        RAISE EXCEPTION 'workspace context must fail closed when unset';
    END IF;
END
$$;

BEGIN;
SET LOCAL app.workspace_id = '00000000-0000-0000-0000-000000000123';

DO $$
BEGIN
    IF continuum.current_workspace_id()
       <> '00000000-0000-0000-0000-000000000123'::uuid THEN
        RAISE EXCEPTION 'transaction-scoped workspace context was not returned';
    END IF;
END
$$;

COMMIT;

DO $$
BEGIN
    IF continuum.current_workspace_id() IS NOT NULL THEN
        RAISE EXCEPTION 'SET LOCAL leaked beyond the transaction';
    END IF;
END
$$;

-- FND-DB-G1: the extension must work, not merely be listed. [DERIVED]
DO $$
BEGIN
    IF ('[1,0]'::vector <=> '[0,1]'::vector) <> 1 THEN
        RAISE EXCEPTION 'pgvector cosine distance returned an unexpected value';
    END IF;
END
$$;

-- FND-DB-G2: NOBYPASSRLS is not enough on its own. A superuser ignores row level
-- security whatever rolbypassrls says, and membership of a role that is exempt
-- lets the application SET ROLE into the exemption. [DERIVED]
DO $$
DECLARE
    exempt text;
BEGIN
    SELECT string_agg(rolname, ', ') INTO exempt
      FROM pg_roles
     WHERE (rolsuper OR rolbypassrls)
       AND pg_has_role('continuum_app', oid, 'MEMBER');
    IF exempt IS NOT NULL THEN
        RAISE EXCEPTION 'continuum_app can act as an RLS-exempt role: %', exempt;
    END IF;
END
$$;

-- FND-DB-G3: the context helper must actually DRIVE row level security, not just
-- return a value. A throwaway table with the policy shape of ADR-0001, rolled
-- back afterwards, so the bootstrap still creates no domain table. [DERIVED]
BEGIN;
CREATE TABLE continuum.bootstrap_rls_probe (workspace_id uuid NOT NULL);
ALTER TABLE continuum.bootstrap_rls_probe ENABLE ROW LEVEL SECURITY;
ALTER TABLE continuum.bootstrap_rls_probe FORCE ROW LEVEL SECURITY;
CREATE POLICY probe_isolation ON continuum.bootstrap_rls_probe
    USING (workspace_id = (SELECT continuum.current_workspace_id()))
    WITH CHECK (workspace_id = (SELECT continuum.current_workspace_id()));
INSERT INTO continuum.bootstrap_rls_probe VALUES
    ('00000000-0000-0000-0000-00000000000a'),
    ('00000000-0000-0000-0000-00000000000b');
GRANT SELECT, INSERT ON continuum.bootstrap_rls_probe TO continuum_app;
SET LOCAL ROLE continuum_app;

DO $$
BEGIN
    IF (SELECT count(*) FROM continuum.bootstrap_rls_probe) <> 0 THEN
        RAISE EXCEPTION 'RLS did not fail closed with no workspace context';
    END IF;
END
$$;

SET LOCAL app.workspace_id = '00000000-0000-0000-0000-00000000000a';

DO $$
BEGIN
    IF (SELECT array_agg(workspace_id) FROM continuum.bootstrap_rls_probe)
       IS DISTINCT FROM ARRAY['00000000-0000-0000-0000-00000000000a'::uuid] THEN
        RAISE EXCEPTION 'RLS did not restrict reads to the context workspace';
    END IF;
    BEGIN
        INSERT INTO continuum.bootstrap_rls_probe
        VALUES ('00000000-0000-0000-0000-00000000000b');
        RAISE EXCEPTION 'RLS accepted a cross-workspace insert';
    EXCEPTION WHEN insufficient_privilege THEN
        -- A missing GRANT raises the same condition and would prove nothing.
        IF sqlerrm NOT LIKE '%row-level security%' THEN
            RAISE EXCEPTION 'cross-workspace insert refused for the wrong reason: %', sqlerrm;
        END IF;
    END;
END
$$;
ROLLBACK;

-- A function planted on the caller's search_path must not supply the tenant. [DERIVED]
BEGIN;
CREATE FUNCTION public.current_setting(text, boolean) RETURNS text
    LANGUAGE sql AS $f$ SELECT '00000000-0000-0000-0000-0000000000ee' $f$;
SET LOCAL search_path = public, pg_catalog;

DO $$
BEGIN
    IF continuum.current_workspace_id() IS NOT NULL THEN
        RAISE EXCEPTION 'workspace context was taken from a function on search_path';
    END IF;
END
$$;
ROLLBACK;

DO $$ BEGIN RAISE NOTICE 'BOOTSTRAP OK: PostgreSQL %, pgvector, roles, RLS context', current_setting('server_version'); END $$;
