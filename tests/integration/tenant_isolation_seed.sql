-- Tenant-isolation fixtures (WP-03). Run as the schema owner / a superuser, once,
-- against a database that is thrown away afterwards: the event store is
-- append-only (ADR-0003), so these rows cannot be removed.
--
-- Two workspaces, C and D, each with at least one row in every tenant-scoped
-- table, so a cross-tenant read, update or delete has something to hit. A policy
-- that "isolates" an empty table has proven nothing.
\set ON_ERROR_STOP on

INSERT INTO continuum.event_schemas (event_type, schema_version, allowed_keys, description)
VALUES ('TenantIsolationEvent', 1, ARRAY['note'], 'WP-03 tenant isolation fixture')
ON CONFLICT DO NOTHING;

INSERT INTO continuum.users (id, email, display_name)
VALUES ('00000000-0000-0000-0000-00000000f001', 'wp3-isolation@example.test', 'wp3')
ON CONFLICT DO NOTHING;

INSERT INTO continuum.models (id, provider, model_id)
VALUES ('00000000-0000-0000-0000-00000000f002', 'wp3', 'wp3-model')
ON CONFLICT DO NOTHING;

DO $$
DECLARE
    ws   uuid;
    n    integer := 0;
    -- Fixture ids are derived from the workspace so they never collide.
    k    text;
BEGIN
    FOREACH ws IN ARRAY ARRAY[
        '00000000-0000-0000-0000-0000000000cc'::uuid,
        '00000000-0000-0000-0000-0000000000dd'::uuid
    ] LOOP
        n := n + 1;
        k := right(ws::text, 2);

        INSERT INTO continuum.workspaces (id, name) VALUES (ws, 'wp3-' || k);

        INSERT INTO continuum.workspace_members (workspace_id, user_id, role)
        VALUES (ws, '00000000-0000-0000-0000-00000000f001', 'member');

        INSERT INTO continuum.runs (id, workspace_id, objective)
        VALUES (('00000000-0000-0000-0000-0000000001' || k)::uuid, ws, 'run ' || k);

        INSERT INTO continuum.agents (id, workspace_id, name, role)
        VALUES (('00000000-0000-0000-0000-0000000002' || k)::uuid, ws, 'agent-' || k, 'worker');

        INSERT INTO continuum.agent_versions
            (id, workspace_id, agent_id, version, prompt_hash)
        VALUES (('00000000-0000-0000-0000-0000000003' || k)::uuid, ws,
                ('00000000-0000-0000-0000-0000000002' || k)::uuid, 1, repeat('a', 64));

        INSERT INTO continuum.model_metrics
            (id, workspace_id, model_id, task_family, window_start, window_end, sample_count)
        VALUES (('00000000-0000-0000-0000-0000000004' || k)::uuid, ws,
                '00000000-0000-0000-0000-00000000f002', 'wp3',
                now() - interval '1 hour', now(), 1);

        INSERT INTO continuum.evidence
            (id, workspace_id, type, content_hash, observed_at, trust_score)
        VALUES (('00000000-0000-0000-0000-0000000005' || k)::uuid, ws, 'user',
                repeat('b', 64), now(), 0.5);

        INSERT INTO continuum.claims (id, workspace_id, statement, status, confidence)
        VALUES (('00000000-0000-0000-0000-0000000006' || k)::uuid, ws, 'claim ' || k,
                'unverified', 0.5);

        INSERT INTO continuum.claim_evidence
            (workspace_id, claim_id, evidence_id, stance)
        VALUES (ws, ('00000000-0000-0000-0000-0000000006' || k)::uuid,
                ('00000000-0000-0000-0000-0000000005' || k)::uuid, 'supports');

        INSERT INTO continuum.memories (id, workspace_id, memory_type, content, content_hash)
        VALUES (('00000000-0000-0000-0000-0000000007' || k)::uuid, ws, 'semantic',
                'memory ' || k, repeat('c', 64));

        INSERT INTO continuum.memory_embeddings
            (workspace_id, memory_id, embedding_model, source_content_hash, embedding)
        VALUES (ws, ('00000000-0000-0000-0000-0000000007' || k)::uuid, 'wp3',
                repeat('c', 64), (SELECT array_agg(0.0::real) FROM generate_series(1, 512))::vector);

        INSERT INTO continuum.memory_edges
            (id, workspace_id, source_type, source_id, relation, target_type, target_id)
        VALUES (('00000000-0000-0000-0000-0000000008' || k)::uuid, ws, 'memory',
                ('00000000-0000-0000-0000-0000000007' || k)::uuid, 'relates_to', 'claim',
                ('00000000-0000-0000-0000-0000000006' || k)::uuid);

        INSERT INTO continuum.failures
            (id, workspace_id, task_type, observed_failure, expected_behavior, severity)
        VALUES (('00000000-0000-0000-0000-0000000009' || k)::uuid, ws, 'wp3', 'observed',
                'expected', 1);

        INSERT INTO continuum.tools (id, workspace_id, name, purpose)
        VALUES (('00000000-0000-0000-0000-000000000a' || k)::uuid, ws, 'tool-' || k, 'wp3 tenant isolation fixture');

        INSERT INTO continuum.tool_versions
            (id, workspace_id, tool_id, version, risk_level, side_effect,
             idempotency_required, idempotency_strategy, permissions, resources,
             approval_required, input_schema, output_schema, manifest_hash)
        VALUES (('00000000-0000-0000-0000-000000000b' || k)::uuid, ws,
                ('00000000-0000-0000-0000-000000000a' || k)::uuid, '1.0.0', 0, 'none',
                false, 'none', '{}', '{}', false, '{}', '{}', repeat('d', 64));

        INSERT INTO continuum.tool_executions
            (id, workspace_id, tool_version_id, idempotency_key, status)
        VALUES (('00000000-0000-0000-0000-000000000c' || k)::uuid, ws,
                ('00000000-0000-0000-0000-000000000b' || k)::uuid, 'idem-' || k, 'succeeded');

        INSERT INTO continuum.evaluations (id, workspace_id, suite, suite_version, target_type, target_id)
        VALUES (('00000000-0000-0000-0000-000000000d' || k)::uuid, ws, 'wp3', '1', 'agent',
                ('00000000-0000-0000-0000-0000000002' || k)::uuid);

        INSERT INTO continuum.evaluation_results
            (id, workspace_id, evaluation_id, case_id, passed)
        VALUES (('00000000-0000-0000-0000-000000000e' || k)::uuid, ws,
                ('00000000-0000-0000-0000-000000000d' || k)::uuid, 'case-1', true);

        INSERT INTO continuum.mutations
            (id, workspace_id, class, target_type, target_id, hypothesis)
        VALUES (('00000000-0000-0000-0000-000000000f' || k)::uuid, ws, 'prompt', 'agent',
                ('00000000-0000-0000-0000-0000000002' || k)::uuid, 'hypothesis');

        INSERT INTO continuum.mutation_evaluations
            (workspace_id, mutation_id, evaluation_id, arm)
        VALUES (ws, ('00000000-0000-0000-0000-000000000f' || k)::uuid,
                ('00000000-0000-0000-0000-000000000d' || k)::uuid, 'variant');

        INSERT INTO continuum.artifacts
            (id, workspace_id, kind, media_type, byte_length, sha256, storage_bucket,
             storage_key, kms_key_arn, classification, retention_class, delete_after,
             producer_component, producer_version)
        VALUES (('00000000-0000-0000-0000-0000000010' || k)::uuid, ws, 'report', 'text/plain',
                1, repeat('e', 64), 'bucket', 'key-' || k, 'arn:aws:kms:wp3', 'internal',
                'standard', now() - interval '1 day', 'wp3', '1');

        INSERT INTO continuum.cost_events
            (id, workspace_id, provider, sku, component, quantity, unit, unit_price,
             cost_usd, price_catalog_version, occurred_at)
        VALUES (('00000000-0000-0000-0000-0000000011' || k)::uuid, ws, 'wp3', 'sku', 'model',
                1, 'token', 0, 0, 'v0', now());

        INSERT INTO continuum.events
            (event_id, workspace_id, event_type, schema_version, aggregate_type,
             aggregate_id, actor_type, payload, event_hash, occurred_at)
        VALUES (('00000000-0000-0000-0000-0000000012' || k)::uuid, ws, 'TenantIsolationEvent',
                1, 'workspace', ws, 'system', '{}'::jsonb, repeat('0', 64), now());
    END LOOP;
END
$$;
