-- Structural tenant-isolation checks (WP-03.1, .3, .4). Catalog inspection only.
--
-- Run as a superuser or the schema owner:
--   psql -v ON_ERROR_STOP=1 -f tests/integration/tenant_isolation_structural.sql
--
-- Every failure is prefixed "STRUCTURAL:" so a mutation harness can tell which
-- phase rejected a corruption.
--
-- PostgreSQL combines permissive policies with OR. A table that still carries
-- its correct policy plus one extra `USING (true)` is wide open, and a check
-- that only looks for the original policy passes. So this file asserts the
-- policy SET is exactly what is expected: one policy per table, no others.
\set ON_ERROR_STOP on
\ir tenant_isolation_inventory.sql

DO $$
DECLARE
    bad text;
    r   record;
    expected_pred text;
BEGIN
    -- 1. Inventory <-> catalog ------------------------------------------------
    SELECT string_agg(c.relname, ', ' ORDER BY c.relname) INTO bad
      FROM pg_class c
      JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'workspace_id' AND NOT a.attisdropped
     WHERE c.relnamespace = 'continuum'::regnamespace AND c.relkind IN ('r', 'p')
       AND c.relname NOT IN (SELECT table_name FROM tenant_inventory);
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'STRUCTURAL: tenant table(s) not in the inventory: %', bad;
    END IF;

    SELECT string_agg(i.table_name, ', ' ORDER BY i.table_name) INTO bad
      FROM tenant_inventory i
     WHERE NOT EXISTS (
        SELECT 1 FROM pg_class c
         WHERE c.relnamespace = 'continuum'::regnamespace
           AND c.relkind IN ('r', 'p') AND c.relname = i.table_name);
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'STRUCTURAL: inventory names table(s) that do not exist: %', bad;
    END IF;

    SELECT string_agg(c.relname, ', ' ORDER BY c.relname) INTO bad
      FROM pg_class c
     WHERE c.relnamespace = 'continuum'::regnamespace AND c.relkind IN ('r', 'p')
       AND c.relname NOT IN (SELECT table_name FROM tenant_inventory)
       AND c.relname NOT IN (SELECT table_name FROM non_tenant_inventory);
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'STRUCTURAL: unclassified table(s) (neither tenant nor registered non-tenant): %', bad;
    END IF;

    -- A registered non-tenant table must really have no tenant column or policy.
    SELECT string_agg(c.relname, ', ') INTO bad
      FROM pg_class c
     WHERE c.relnamespace = 'continuum'::regnamespace
       AND c.relname IN (SELECT table_name FROM non_tenant_inventory)
       AND (EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid
                     AND a.attname = 'workspace_id' AND NOT a.attisdropped)
            OR EXISTS (SELECT 1 FROM pg_policies p
                        WHERE p.schemaname = 'continuum' AND p.tablename = c.relname));
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'STRUCTURAL: registered non-tenant table has a tenant column or policy: %', bad;
    END IF;

    -- 2. RLS enabled and forced on every tenant table ------------------------
    SELECT string_agg(c.relname, ', ' ORDER BY c.relname) INTO bad
      FROM pg_class c JOIN tenant_inventory i ON i.table_name = c.relname
     WHERE c.relnamespace = 'continuum'::regnamespace
       AND NOT (c.relrowsecurity AND c.relforcerowsecurity);
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'STRUCTURAL: row level security not both enabled and FORCED on: %', bad;
    END IF;

    -- 3. Policy set is exactly one canonical policy per tenant table ----------
    SELECT string_agg(tablename || '.' || policyname, ', ' ORDER BY tablename, policyname) INTO bad
      FROM pg_policies
     WHERE schemaname = 'continuum' AND tablename NOT IN (SELECT table_name FROM tenant_inventory);
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'STRUCTURAL: policy on a table outside the tenant inventory: %', bad;
    END IF;

    FOR r IN SELECT table_name, tenant_column FROM tenant_inventory ORDER BY table_name LOOP
        expected_pred := format(
            '(%1$s=(SELECTcontinuum.current_workspace_id()AScurrent_workspace_id))',
            r.tenant_column);

        IF (SELECT count(*) FROM pg_policies
             WHERE schemaname = 'continuum' AND tablename = r.table_name) <> 1 THEN
            RAISE EXCEPTION 'STRUCTURAL: % must have exactly one policy, has: %', r.table_name,
                (SELECT coalesce(string_agg(policyname || '/' || permissive || '/' || cmd, ', '), 'none')
                   FROM pg_policies WHERE schemaname = 'continuum' AND tablename = r.table_name);
        END IF;

        FOR bad IN
            SELECT format('%s: policy %s permissive=%s cmd=%s roles=%s',
                          r.table_name, policyname, permissive, cmd, roles)
              FROM pg_policies
             WHERE schemaname = 'continuum' AND tablename = r.table_name
               AND (policyname <> r.table_name || '_tenant_isolation'
                    OR permissive <> 'PERMISSIVE' OR cmd <> 'ALL' OR roles <> '{public}')
        LOOP
            RAISE EXCEPTION 'STRUCTURAL: unexpected policy shape: %', bad;
        END LOOP;

        FOR bad IN
            SELECT format('%s: USING %s / WITH CHECK %s', r.table_name, qual, with_check)
              FROM pg_policies
             WHERE schemaname = 'continuum' AND tablename = r.table_name
               AND (regexp_replace(coalesce(qual, ''), '\s', '', 'g') <> expected_pred
                    OR regexp_replace(coalesce(with_check, ''), '\s', '', 'g') <> expected_pred)
        LOOP
            RAISE EXCEPTION 'STRUCTURAL: tenant predicate is not the canonical one: %', bad;
        END LOOP;
    END LOOP;

    -- 4. The helper the predicate relies on is the fail-closed one ------------
    IF EXISTS (SELECT 1 FROM pg_proc WHERE oid = 'continuum.current_workspace_id'::regproc AND prosecdef) THEN
        RAISE EXCEPTION 'STRUCTURAL: current_workspace_id() must not be SECURITY DEFINER';
    END IF;
    IF regexp_replace(
           (SELECT prosrc FROM pg_proc WHERE oid = 'continuum.current_workspace_id'::regproc),
           '\s', '', 'g')
       <> 'SELECTNULLIF(pg_catalog.current_setting(''app.workspace_id'',true),'''')::uuid;' THEN
        RAISE EXCEPTION 'STRUCTURAL: current_workspace_id() body changed: %',
            (SELECT prosrc FROM pg_proc WHERE oid = 'continuum.current_workspace_id'::regproc);
    END IF;

    -- 5. No grant to PUBLIC on a tenant table ---------------------------------
    SELECT string_agg(c.relname, ', ' ORDER BY c.relname) INTO bad
      FROM pg_class c JOIN tenant_inventory i ON i.table_name = c.relname,
           LATERAL aclexplode(coalesce(c.relacl, acldefault('r', c.relowner))) acl
     WHERE c.relnamespace = 'continuum'::regnamespace AND acl.grantee = 0;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'STRUCTURAL: privileges granted to PUBLIC on tenant table(s): %', bad;
    END IF;

    -- 6. A view over a tenant table reads with its OWNER's rights, which bypass
    --    RLS, unless it is security_invoker. It is only safe while nobody but
    --    its owner can read it.
    FOR r IN
        SELECT c.relname, c.reloptions, c.relowner
          FROM pg_class c
         WHERE c.relnamespace = 'continuum'::regnamespace AND c.relkind IN ('v', 'm')
           AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid
                        AND a.attname = 'workspace_id' AND NOT a.attisdropped)
    LOOP
        IF NOT coalesce(r.reloptions @> ARRAY['security_invoker=true'], false) THEN
            SELECT string_agg(DISTINCT coalesce(ro.rolname, 'PUBLIC'), ', ') INTO bad
              FROM pg_class c,
                   LATERAL aclexplode(coalesce(c.relacl, acldefault('r', c.relowner))) acl
              LEFT JOIN pg_roles ro ON ro.oid = acl.grantee
             WHERE c.oid = format('continuum.%I', r.relname)::regclass
               AND acl.grantee <> c.relowner AND acl.privilege_type = 'SELECT';
            IF bad IS NOT NULL THEN
                RAISE EXCEPTION
                    'STRUCTURAL: view % exposes workspace_id without security_invoker and is readable by %: it bypasses RLS',
                    r.relname, bad;
            END IF;
        END IF;
    END LOOP;

    RAISE NOTICE 'STRUCTURAL OK: % tenant tables, one canonical policy each, RLS forced, helper fail-closed, no PUBLIC grants, no RLS-bypassing view',
        (SELECT count(*) FROM tenant_inventory);
END
$$;
