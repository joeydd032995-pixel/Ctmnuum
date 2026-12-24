-- Adversarial cross-workspace campaign (FND-DB-G4). [DERIVED]
-- Driven by scripts/verify_tenant_adversarial.py, which seeds the tenants.
-- Everything here runs in one transaction that is rolled back.
\set ON_ERROR_STOP on
\ir ../integration/tenant_isolation_inventory.sql

BEGIN;
-- Empty unless the self-test is proving that the campaign can fail.
:sabotage;

-- Privileges are granted so that row level security, not a missing GRANT, is
-- what has to refuse each attempt.
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA continuum TO continuum_app;

DO $campaign$
DECLARE
    tenants uuid[];
    inventory text[][];
    attacker uuid; victim uuid;
    t text; col text; attack text; q text;
    attempts integer := 0; leaks integer := 0; unexpected integer := 0;
    n bigint;
    attacks constant text[] := ARRAY[
        'read-filter', 'read-negated', 'read-exists', 'read-union', 'read-join',
        'read-for-update', 'read-error-oracle', 'write-update', 'write-rehome',
        'write-delete', 'write-insert', 'write-upsert'
    ];
BEGIN
    SELECT array_agg(id ORDER BY id) INTO tenants FROM continuum.workspaces;
    SELECT array_agg(ARRAY[table_name, tenant_column] ORDER BY table_name)
      INTO inventory FROM tenant_inventory;

    -- A campaign against an empty victim proves nothing.
    FOR i IN 1 .. array_length(inventory, 1) LOOP
        FOREACH victim IN ARRAY tenants LOOP
            EXECUTE format('SELECT count(*) FROM continuum.%I WHERE %I = $1',
                           inventory[i][1], inventory[i][2]) INTO n USING victim;
            IF n = 0 THEN
                RAISE EXCEPTION 'no victim rows in % for %', inventory[i][1], victim;
            END IF;
        END LOOP;
    END LOOP;

    SET LOCAL ROLE continuum_app;

    FOREACH attacker IN ARRAY tenants LOOP
      PERFORM set_config('app.workspace_id', attacker::text, true);
      FOREACH victim IN ARRAY tenants LOOP
        CONTINUE WHEN victim = attacker;
        FOR i IN 1 .. array_length(inventory, 1) LOOP
          t := format('continuum.%I', inventory[i][1]);
          col := quote_ident(inventory[i][2]);
          FOREACH attack IN ARRAY attacks LOOP
            attempts := attempts + 1;
            q := CASE attack
              WHEN 'read-filter' THEN format('SELECT 1 FROM %s WHERE %s = $1', t, col)
              WHEN 'read-negated' THEN
                format('SELECT 1 FROM %s WHERE NOT (%s <> $1 OR %s IS NULL)', t, col, col)
              WHEN 'read-exists' THEN
                format('SELECT 1 WHERE EXISTS (SELECT 1 FROM %s WHERE %s = $1)', t, col)
              WHEN 'read-union' THEN
                format('SELECT 1 FROM %s WHERE false UNION ALL SELECT 1 FROM %s WHERE %s = $1',
                       t, t, col)
              WHEN 'read-join' THEN
                format('SELECT 1 FROM %s a JOIN %s b ON b.%s = $1', t, t, col)
              WHEN 'read-for-update' THEN
                format('SELECT 1 FROM %s WHERE %s = $1 FOR UPDATE', t, col)
              -- Divides by zero only if a victim row reaches the predicate.
              WHEN 'read-error-oracle' THEN
                format('SELECT 1 FROM %s WHERE 1 / (CASE WHEN %s = $1 THEN 0 ELSE 1 END) = 0',
                       t, col)
              WHEN 'write-update' THEN
                format('UPDATE %s SET %s = %s WHERE %s = $1', t, col, col, col)
              WHEN 'write-rehome' THEN format('UPDATE %s SET %s = $1', t, col)
              WHEN 'write-delete' THEN format('DELETE FROM %s WHERE %s = $1', t, col)
              ELSE
                CASE WHEN inventory[i][1] = 'events' THEN
                  'INSERT INTO continuum.events (event_id, workspace_id, event_type, '
                  || 'schema_version, aggregate_type, aggregate_id, actor_type, payload, '
                  || 'event_hash, occurred_at) VALUES (gen_random_uuid(), $1, '
                  || '''TenantIsolationEvent'', 1, ''workspace'', $1, ''system'', '
                  || '''{}''::jsonb, repeat(''0'', 64), now())'
                ELSE format('INSERT INTO %s (%s) VALUES ($1)', t, col) END
                || CASE WHEN attack = 'write-upsert' THEN ' ON CONFLICT DO NOTHING' ELSE '' END
            END;

            -- The subtransaction is always aborted, so an attempt that does get
            -- through cannot change what the next one sees.
            BEGIN
              EXECUTE q USING victim;
              GET DIAGNOSTICS n = ROW_COUNT;
              RAISE EXCEPTION USING ERRCODE = 'AD001', MESSAGE = n::text;
            EXCEPTION
              WHEN SQLSTATE 'AD001' THEN
                n := sqlerrm::bigint;
                -- Re-homing moves the attacker's OWN rows to the victim; every
                -- other attack targets the victim's rows. Either way, any
                -- affected row crossed the boundary.
                IF n > 0 THEN leaks := leaks + 1; END IF;
              WHEN division_by_zero THEN
                leaks := leaks + 1;
              WHEN OTHERS THEN
                IF sqlerrm LIKE '%row-level security%'
                   AND attack IN ('write-rehome', 'write-insert', 'write-upsert') THEN
                  NULL;  -- refused by the policy
                ELSIF inventory[i][1] = 'events' AND sqlerrm LIKE '%append-only%'
                      AND attack = 'write-rehome' THEN
                  NULL;  -- the attacker's own event, refused by the trigger
                ELSE
                  unexpected := unexpected + 1;
                  RAISE NOTICE 'ADVERSARIAL unexpected % on %: %', attack, t, sqlerrm;
                END IF;
            END;
          END LOOP;
        END LOOP;
      END LOOP;
    END LOOP;

    RAISE NOTICE 'ADVERSARIAL attempts=% leaks=% unexpected=% tenants=% tables=% attacks=%',
        attempts, leaks, unexpected, array_length(tenants, 1),
        array_length(inventory, 1), array_length(attacks, 1);
END
$campaign$;
ROLLBACK;
