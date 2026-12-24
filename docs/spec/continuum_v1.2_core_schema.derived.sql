-- Continuum v1.2 — Core PostgreSQL DDL (DERIVED RECONSTRUCTION)
--
-- STATUS: DERIVED. THIS IS NOT RECOVERED v1.2 SOURCE TEXT.
--
-- Companion to docs/spec/Continuum_v1.2_Core_Implementation_Artifact.derived.md,
-- which carries the full provenance tagging and the list of decisions still
-- requiring ADR approval. Provenance tags below use the same legend:
--
--   [V12]      stated directly in the v1.2 report
--   [V11]      carried from the v1.0/v1.1 predecessor architecture
--   [DERIVED]  inferred from a cited v1.2 invariant
--   [DECISION] no source support; requires ADR approval
--
-- This file exists to be executed, so that the reconstruction is verified to be
-- valid PostgreSQL 18 + pgvector rather than merely plausible prose. Applying it
-- does NOT adopt it as the production schema: FND-DB-DOMAIN remains blocked by
-- SRC-001 until the decisions in §8 of the companion document are approved.

\set ON_ERROR_STOP on

-- ---------------------------------------------------------------------------
-- 1. Schema, extensions, roles                       (approved under ADR-0001)
-- ---------------------------------------------------------------------------

CREATE SCHEMA IF NOT EXISTS continuum;               -- [V12]
CREATE EXTENSION IF NOT EXISTS vector;               -- [V12]
CREATE EXTENSION IF NOT EXISTS citext;               -- [DECISION] case-insensitive email

-- [V12] "Large content exceeding 256 KiB SHOULD NOT live inside JSONB. It
-- becomes an S3 artifact and is referenced by UUID and SHA-256." Encoding that
-- as a domain makes the rule structural instead of advisory: an oversized
-- payload is rejected at write time rather than discovered later.
-- [DERIVED] encoding; the rule is v1.2, the domain is not.
-- [DECISION: ADR-0004] Event payloads are bounded far below the general
-- >256 KiB offload rule. The event store is append-only and hash-chained: it is
-- the one place a mistake cannot be corrected, so bulk content must go to an
-- artifact and be referenced, not inlined. 8 KiB comfortably holds identifiers,
-- a status, counters and a hash; it does not hold a document or a transcript.
CREATE DOMAIN continuum.jsonb_8k AS jsonb
    CHECK (VALUE IS NULL OR octet_length(VALUE::text) <= 8192);

CREATE DOMAIN continuum.jsonb_256k AS jsonb
    CHECK (VALUE IS NULL OR octet_length(VALUE::text) <= 262144);

-- [V12] the application role MUST NOT have BYPASSRLS. Creation alone is not
-- sufficient: if infrastructure provisioned the role earlier, or it was altered
-- since, a CREATE-if-absent block silently leaves BYPASSRLS in place while the
-- schema still reports success. Attributes are therefore reasserted every run.
DO $$
DECLARE
    r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['continuum_app','continuum_migration','continuum_maintenance'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN NOBYPASSRLS', r);
        ELSE
            EXECUTE format('ALTER ROLE %I NOLOGIN NOBYPASSRLS', r);
        END IF;
    END LOOP;
END
$$;

-- [V12] transaction-scoped tenant context; fails closed when unset
-- [DERIVED] current_setting is schema-qualified so that a same-named function on the
-- caller's search_path cannot supply the tenant.
CREATE OR REPLACE FUNCTION continuum.current_workspace_id()
RETURNS uuid LANGUAGE sql STABLE PARALLEL SAFE AS $$
    SELECT NULLIF(pg_catalog.current_setting('app.workspace_id', true), '')::uuid;
$$;

-- ---------------------------------------------------------------------------
-- 2. Enumerated types
-- ---------------------------------------------------------------------------

CREATE TYPE continuum.claim_status AS ENUM (          -- [V11] ClaimStatus
    'supported', 'contested', 'inferred', 'unverified', 'falsified');

CREATE TYPE continuum.evidence_type AS ENUM (         -- [V11] EvidenceType
    'user', 'first_party', 'verified_connector',
    'public_source', 'experiment', 'tool_result');

CREATE TYPE continuum.memory_status AS ENUM (         -- [V12] lifecycle + invalidation
    'temporary', 'candidate', 'validated', 'durable', 'invalidated');

CREATE TYPE continuum.memory_type AS ENUM (           -- [DECISION]
    'semantic', 'episodic', 'procedural', 'failure');

CREATE TYPE continuum.artifact_classification AS ENUM (  -- [V12] artifact manifest
    'public', 'internal', 'confidential', 'restricted');

CREATE TYPE continuum.retention_class AS ENUM (       -- [V12] artifact manifest
    'ephemeral', 'standard', 'durable', 'immutable', 'legal_hold');

CREATE TYPE continuum.side_effect AS ENUM (           -- [V12] tool manifest
    'none', 'internal_write', 'reversible_external_write', 'irreversible_external_write');

CREATE TYPE continuum.idempotency_strategy AS ENUM (  -- [V12] tool manifest
    'none', 'caller_key', 'provider_key', 'database_dedup');

CREATE TYPE continuum.mutation_class AS ENUM (        -- [V12] Evolution section
    'agent', 'prompt', 'tool', 'workflow',
    'retrieval', 'model_route', 'policy', 'context_budget');

CREATE TYPE continuum.promotion_stage AS ENUM (       -- [DERIVED] from the v1.2 pipeline
    'proposed', 'quarantined', 'benchmarked', 'shadow',
    'canary', 'approved', 'promoted', 'rejected', 'rolled_back');

CREATE TYPE continuum.run_status AS ENUM (            -- [DECISION]
    'accepted', 'running', 'succeeded', 'failed', 'cancelled');

-- ---------------------------------------------------------------------------
-- 3. Tenancy and identity
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.users (
    id           uuid PRIMARY KEY,                                    -- [DERIVED]
    email        citext NOT NULL UNIQUE,                              -- [DECISION]
    display_name text,                                                -- [DECISION]
    status       text NOT NULL DEFAULT 'active',                      -- [DECISION]
    created_at   timestamptz NOT NULL DEFAULT now(),                  -- [V11]
    updated_at   timestamptz NOT NULL DEFAULT now()                   -- [DECISION]
);

CREATE TABLE continuum.workspaces (
    id         uuid PRIMARY KEY,                                      -- [V12]
    name       text NOT NULL,                                         -- [DECISION]
    plan_tier  text NOT NULL DEFAULT 'free'                           -- [V12] fairness weights per tier
        CHECK (plan_tier IN ('free','pro','team','enterprise','internal')),
    status     text NOT NULL DEFAULT 'active',                        -- [DECISION]
    created_at timestamptz NOT NULL DEFAULT now(),                    -- [V11]
    updated_at timestamptz NOT NULL DEFAULT now()                     -- [DECISION]
);

CREATE TABLE continuum.workspace_members (
    workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES continuum.users(id) ON DELETE CASCADE,
    role         text NOT NULL DEFAULT 'member'                       -- [DECISION]
        CHECK (role IN ('owner','admin','member','viewer')),
    created_at   timestamptz NOT NULL DEFAULT now(),                  -- [V11]
    PRIMARY KEY (workspace_id, user_id)                               -- [DERIVED]
);

-- ---------------------------------------------------------------------------
-- 4. Runs
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.runs (
    id              uuid PRIMARY KEY,                                 -- [V12]
    workspace_id    uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    created_by      uuid REFERENCES continuum.users(id),              -- [DECISION]
    status          continuum.run_status NOT NULL DEFAULT 'accepted', -- [DECISION]
    objective       text NOT NULL,                                    -- [DERIVED]
    depth           text NOT NULL DEFAULT 'standard'                  -- [V12] Deep/Critical named
        CHECK (depth IN ('quick','standard','deep','critical')),
    token_budget    integer CHECK (token_budget > 0 AND token_budget <= 200000),  -- [V12]
    budget_usd      numeric(12,6),                                    -- [V12] ModelRequest.budget_usd
    deadline_at     timestamptz,                                      -- [V12] ActivityContext.deadline_at
    workflow_id     text,                                             -- [DERIVED]
    workflow_run_id text,                                             -- [DERIVED]
    trace_id        char(32) CHECK (trace_id ~ '^[0-9a-f]{32}$'),     -- [V12] pattern
    started_at      timestamptz,                                      -- [DECISION]
    completed_at    timestamptz,                                      -- [DECISION]
    created_at      timestamptz NOT NULL DEFAULT now(),                -- [V11]
    -- [DERIVED] tenant-qualified key so children can reference (workspace_id, id)
    UNIQUE (workspace_id, id)
);

CREATE INDEX runs_workspace_created_idx
    ON continuum.runs (workspace_id, created_at DESC);                -- [DERIVED]

-- ---------------------------------------------------------------------------
-- 5. Agents
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.agents (
    id           uuid PRIMARY KEY,                                    -- [V12]
    workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    name         text NOT NULL,                                       -- [DECISION]
    role         text NOT NULL,                                       -- [V12] agent roles named
    status       text NOT NULL DEFAULT 'active',                      -- [DECISION]
    created_at   timestamptz NOT NULL DEFAULT now(),                  -- [V11]
    UNIQUE (workspace_id, name),                                      -- [DECISION]
    -- [DERIVED] tenant-qualified key so children can reference (workspace_id, id)
    UNIQUE (workspace_id, id)
);

CREATE TABLE continuum.agent_versions (
    id                 uuid PRIMARY KEY,                              -- [V12] agent_version_id
    agent_id           uuid NOT NULL,                                 -- [V12]
    workspace_id       uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, agent_id)
        REFERENCES continuum.agents (workspace_id, id) ON DELETE CASCADE,
    version            integer NOT NULL,                              -- [DERIVED]
    prompt_hash        char(64) NOT NULL,                             -- [DERIVED] prompts are versioned
    prompt_artifact_id uuid,                                          -- [V12] >256 KiB to S3
    config             jsonb NOT NULL DEFAULT '{}'::jsonb,            -- [DECISION]
    output_schema_id   text,                                          -- [V12] ExecuteAgentInput
    status             continuum.promotion_stage NOT NULL DEFAULT 'promoted',  -- [DERIVED]
    created_at         timestamptz NOT NULL DEFAULT now(),            -- [V11]
    UNIQUE (agent_id, version),                                       -- [DERIVED]
    -- [DERIVED] tenant-qualified key so children can reference (workspace_id, id)
    UNIQUE (workspace_id, id)
);

-- ---------------------------------------------------------------------------
-- 6. Models
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.models (
    id           uuid PRIMARY KEY,                                    -- [V12]
    provider     text NOT NULL,                                       -- [V12] ModelResponse.provider
    model_id     text NOT NULL,                                       -- [V12] ModelResponse.model_id
    snapshot_id  text,                                                -- [V12] ModelResponse.snapshot_id
    profile      text CHECK (profile IN ('economical','high_reasoning','embedding')),  -- [V12]
    status       text NOT NULL DEFAULT 'active'                       -- [V12] hard router filter
        CHECK (status IN ('active','shadow','deprecated','disabled')),
    capabilities jsonb NOT NULL DEFAULT '{}'::jsonb,                  -- [V12] capabilities()
    created_at   timestamptz NOT NULL DEFAULT now(),                  -- [V11]
    UNIQUE (provider, model_id, snapshot_id)                          -- [DERIVED]
);

CREATE TABLE continuum.model_metrics (
    id                uuid PRIMARY KEY,                               -- [V12]
    model_id          uuid NOT NULL REFERENCES continuum.models(id) ON DELETE CASCADE,
    workspace_id      uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    task_family       text NOT NULL,                                  -- [V12] ModelRequest.task_family
    window_start      timestamptz NOT NULL,                           -- [DECISION]
    window_end        timestamptz NOT NULL,                           -- [DECISION]
    sample_count      integer NOT NULL CHECK (sample_count >= 0),     -- [DECISION]
    success_rate      double precision CHECK (success_rate BETWEEN 0 AND 1),      -- [V12] Q
    calibration_error double precision CHECK (calibration_error >= 0),            -- [V12] ECE gate
    brier_score       double precision CHECK (brier_score >= 0),                  -- [V12] Brier gate
    p95_latency_ms    integer,                                        -- [V12] L
    availability      double precision CHECK (availability BETWEEN 0 AND 1),      -- [V12] A
    mean_cost_usd     numeric(12,6),                                  -- [V12] K
    created_at        timestamptz NOT NULL DEFAULT now()              -- [V11]
);

-- ---------------------------------------------------------------------------
-- 7. Claims and evidence                              [V11] typed source models
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.evidence (
    id                  uuid PRIMARY KEY,                             -- [V11] Evidence.id
    workspace_id        uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    run_id              uuid,                                         -- [V11]
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    --
    -- The (run_id) column list is load-bearing. A bare ON DELETE SET NULL
    -- nulls EVERY referencing column, workspace_id included -- and that
    -- column is NOT NULL here and is the RLS discriminator, so the delete
    -- would fail at best and silently unscope the row at worst.
    FOREIGN KEY (workspace_id, run_id)
        REFERENCES continuum.runs (workspace_id, id) ON DELETE SET NULL (run_id),
    type                continuum.evidence_type NOT NULL,             -- [V11]
    uri                 text,                                         -- [V11]
    content_hash        char(64) NOT NULL,                            -- [V11]
    observed_at         timestamptz NOT NULL,                         -- [V11]
    valid_from          timestamptz,                                  -- [V11]
    valid_until         timestamptz,                                  -- [V11]
    trust_score         double precision NOT NULL                     -- [V11] ge=0 le=1
        CHECK (trust_score BETWEEN 0 AND 1),
    payload             continuum.jsonb_256k NOT NULL DEFAULT '{}'::jsonb,           -- [V11 shape] [DERIVED bound]
    payload_artifact_id uuid,                                         -- [V12] >256 KiB to S3
    trace_id            char(32),                                     -- [V11]
    created_at          timestamptz NOT NULL DEFAULT now(),            -- [V11]
    -- [DERIVED] tenant-qualified key so children can reference (workspace_id, id)
    UNIQUE (workspace_id, id)
);

CREATE TABLE continuum.claims (
    id                       uuid PRIMARY KEY,                        -- [V11] Claim.id
    workspace_id             uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    run_id                   uuid,                                    -- [V11]
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, run_id)
        REFERENCES continuum.runs (workspace_id, id) ON DELETE SET NULL (run_id),
    statement                text NOT NULL,                           -- [V11]
    status                   continuum.claim_status NOT NULL,         -- [V11]
    confidence               double precision NOT NULL                -- [V11] ge=0 le=1
        CHECK (confidence BETWEEN 0 AND 1),
    assumptions              text[] NOT NULL DEFAULT '{}',            -- [V11]
    falsification_conditions text[] NOT NULL DEFAULT '{}',            -- [V11]
    created_by_agent_version uuid,                                    -- [V11]
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, created_by_agent_version)
        REFERENCES continuum.agent_versions (workspace_id, id),
    superseded_by            uuid,                                    -- [DERIVED]
    trace_id                 char(32),                                -- [V11]
    created_at               timestamptz NOT NULL DEFAULT now(),       -- [V11]
    -- [DERIVED] tenant-qualified key so children can reference (workspace_id, id)
    UNIQUE (workspace_id, id),
    -- [DERIVED] a claim may only be superseded within its own tenant
    FOREIGN KEY (workspace_id, superseded_by)
        REFERENCES continuum.claims(workspace_id, id)
);

CREATE TABLE continuum.claim_evidence (
    claim_id     uuid NOT NULL,
    evidence_id  uuid NOT NULL,
    workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    -- [DERIVED] composite FKs. A single-column FK proves only that the parent
    -- row exists; it does NOT prove the parent belongs to this tenant, so a
    -- caller who knows another workspace's UUID could associate across tenants
    -- while still satisfying the RLS predicate on this row.
    FOREIGN KEY (workspace_id, claim_id)
        REFERENCES continuum.claims(workspace_id, id) ON DELETE CASCADE,
    FOREIGN KEY (workspace_id, evidence_id)
        REFERENCES continuum.evidence(workspace_id, id) ON DELETE CASCADE,
    stance       text NOT NULL CHECK (stance IN ('supports','opposes')),  -- [V11]
    weight       double precision CHECK (weight BETWEEN 0 AND 1),     -- [DECISION]
    created_at   timestamptz NOT NULL DEFAULT now(),                  -- [V11]
    PRIMARY KEY (claim_id, evidence_id, stance)                       -- [DERIVED]
);

CREATE INDEX claim_evidence_evidence_idx
    ON continuum.claim_evidence (evidence_id);                        -- [DERIVED]

-- ---------------------------------------------------------------------------
-- 8. Memory
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.memories (
    id                  uuid PRIMARY KEY,                             -- [V12]
    workspace_id        uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    memory_type         continuum.memory_type NOT NULL,               -- [V12] selected in source query
    content             text NOT NULL,                                -- [V12]
    content_hash        char(64) NOT NULL,                            -- [V12] hash-mismatch gate
    content_artifact_id uuid,                                         -- [V12] >256 KiB to S3
    status              continuum.memory_status NOT NULL DEFAULT 'temporary',  -- [V12]
    invalidated_at      timestamptz,                                  -- [V12]
    superseded_by       uuid,                                         -- [V12]
    valid_from          timestamptz,                                  -- [V12]
    valid_until         timestamptz,                                  -- [V12]
    freshness_class     text NOT NULL DEFAULT 'slow_changing'         -- [V12] half-life classes
        CHECK (freshness_class IN ('highly_dynamic','dynamic','slow_changing','stable')),
    salience            double precision CHECK (salience BETWEEN 0 AND 1),  -- [V12]
    utility             double precision CHECK (utility BETWEEN 0 AND 1),   -- [V12]
    source_run_id       uuid,                                         -- [DERIVED]
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, source_run_id)
        REFERENCES continuum.runs (workspace_id, id) ON DELETE SET NULL (source_run_id),
    -- [DERIVED] generated, not plain. As a bare column this was declared and
    -- indexed but never populated by anything, so the v1.2 lexical-retrieval
    -- half of hybrid search would have matched nothing.
    search_tsv          tsvector GENERATED ALWAYS AS
                            (to_tsvector('english', content)) STORED,
    trace_id            char(32),                                     -- [V11]
    created_at          timestamptz NOT NULL DEFAULT now(),            -- [V11]
    -- [DERIVED] tenant-qualified key so children can reference (workspace_id, id)
    UNIQUE (workspace_id, id),
    -- [DERIVED] a memory may only be superseded within its own tenant
    FOREIGN KEY (workspace_id, superseded_by)
        REFERENCES continuum.memories(workspace_id, id)
);

CREATE INDEX memories_fts_idx ON continuum.memories USING gin (search_tsv);   -- [DERIVED]
CREATE INDEX memories_workspace_status_idx
    ON continuum.memories (workspace_id, status)
    WHERE invalidated_at IS NULL;                                     -- [DERIVED]

-- [V12] reproduced verbatim from the one complete DDL block in the source
CREATE TABLE continuum.memory_embeddings (
    memory_id uuid NOT NULL
        REFERENCES continuum.memories(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL
        REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    embedding_model text NOT NULL,
    embedding_version text NOT NULL DEFAULT 'v1',
    dimensions smallint NOT NULL DEFAULT 512
        CHECK (dimensions = 512),
    source_content_hash char(64) NOT NULL,
    embedding vector(512) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (
        memory_id,
        embedding_model,
        embedding_version
    )
);

CREATE INDEX memory_embeddings_hnsw_cosine_idx
ON continuum.memory_embeddings
USING hnsw (embedding vector_cosine_ops)
WITH (
    m = 16,
    ef_construction = 64
);

-- [DERIVED] hardening, added OUTSIDE the verbatim block above so the reproduced
-- v1.2 text stays unmodified.
--
-- Note what this implies about the source: v1.2's own DDL declares
-- `memory_id REFERENCES continuum.memories(id)` and `workspace_id REFERENCES
-- continuum.workspaces(id)` as INDEPENDENT constraints. Referential integrity
-- does not require the referenced memory to belong to the referencing row's
-- workspace, so the published DDL permits an embedding in workspace A to point
-- at a memory in workspace B. That contradicts the v1.2 hard gate of zero
-- cross-workspace access, and is a defect in the source rather than in this
-- reconstruction. The composite constraint below closes it.
ALTER TABLE continuum.memory_embeddings
    ADD CONSTRAINT memory_embeddings_tenant_fk
    FOREIGN KEY (workspace_id, memory_id)
    REFERENCES continuum.memories(workspace_id, id) ON DELETE CASCADE;

-- [DERIVED] and the single-column FK the verbatim block declares is now
-- redundant: both of its columns are NOT NULL, so the composite constraint
-- above checks everything it checked and the tenancy besides. Left in place
-- it is a second per-row referential trigger that proves nothing, and it is
-- the one remaining foreign key in this schema that names a tenant-scoped
-- parent by id alone -- which assertion 33 rejects on sight.
ALTER TABLE continuum.memory_embeddings
    DROP CONSTRAINT memory_embeddings_memory_id_fkey;

-- [V11] knowledge_edges shape, identical in v1.0 and v1.1
CREATE TABLE continuum.memory_edges (
    id           uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    source_type  text NOT NULL,
    source_id    uuid NOT NULL,
    relation     text NOT NULL,
    target_type  text NOT NULL,
    target_id    uuid NOT NULL,
    weight       double precision NOT NULL DEFAULT 1,
    valid_from   timestamptz,
    valid_until  timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX memory_edges_source_idx
    ON continuum.memory_edges (workspace_id, source_type, source_id);  -- [DERIVED]
CREATE INDEX memory_edges_target_idx
    ON continuum.memory_edges (workspace_id, target_type, target_id);  -- [DERIVED]

-- ---------------------------------------------------------------------------
-- 9. Failures                                        [V11] FailureRecord model
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.failures (
    id                   uuid PRIMARY KEY,                            -- [V12]
    workspace_id         uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    run_id               uuid,                                        -- [V11]
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, run_id)
        REFERENCES continuum.runs (workspace_id, id) ON DELETE SET NULL (run_id),
    task_type            text NOT NULL,                               -- [V11]
    observed_failure     text NOT NULL,                               -- [V11]
    expected_behavior    text NOT NULL,                               -- [V11]
    root_cause           text,                                        -- [V11] nullable
    contributing_factors text[] NOT NULL DEFAULT '{}',                -- [V11]
    missed_signals       text[] NOT NULL DEFAULT '{}',                -- [V11]
    corrective_rule      text,                                        -- [V11] nullable
    regression_test_id   text,                                        -- [V11] nullable
    severity             integer NOT NULL,                            -- [V11]
    trace_id             char(32),                                    -- [V11]
    created_at           timestamptz NOT NULL DEFAULT now()           -- [V11]
);

-- ---------------------------------------------------------------------------
-- 10. Tools                                          [V12] tool manifest schema
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.tools (
    id           uuid PRIMARY KEY,                                    -- [V12]
    workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    name         text NOT NULL CHECK (name ~ '^[a-z0-9][a-z0-9._-]{2,127}$'),  -- [V12] verbatim
    purpose      text NOT NULL CHECK (length(purpose) >= 8),          -- [V12] minLength 8
    status       text NOT NULL DEFAULT 'active',                      -- [DECISION]
    created_at   timestamptz NOT NULL DEFAULT now(),                  -- [V11]
    UNIQUE (workspace_id, name),                                      -- [DERIVED]
    -- [DERIVED] tenant-qualified key so children can reference (workspace_id, id)
    UNIQUE (workspace_id, id)
);

CREATE TABLE continuum.tool_versions (
    id                   uuid PRIMARY KEY,                            -- [V12]
    tool_id              uuid NOT NULL,                               -- [V12]
    workspace_id         uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, tool_id)
        REFERENCES continuum.tools (workspace_id, id) ON DELETE CASCADE,
    version              text NOT NULL                                -- [V12] semver, verbatim
        CHECK (version ~ '^[0-9]+\.[0-9]+\.[0-9]+$'),
    risk_level           smallint NOT NULL CHECK (risk_level BETWEEN 0 AND 4),  -- [V12]
    side_effect          continuum.side_effect NOT NULL,              -- [V12]
    reversible           boolean,                                     -- [V12]
    idempotency_required boolean NOT NULL,                            -- [V12]
    idempotency_strategy continuum.idempotency_strategy NOT NULL,     -- [V12]
    permissions          jsonb NOT NULL,                              -- [V12]
    resources            jsonb NOT NULL,                              -- [V12]
    approval_required    boolean NOT NULL,                            -- [V12]
    input_schema         jsonb NOT NULL,                              -- [V12]
    output_schema        jsonb NOT NULL,                              -- [V12]
    provenance           jsonb,                                       -- [V12]
    image_digest         text,                                        -- [V12] digest gate
    manifest_hash        char(64) NOT NULL,                           -- [DERIVED]
    promotion_stage      continuum.promotion_stage NOT NULL DEFAULT 'proposed',  -- [V12]
    created_at           timestamptz NOT NULL DEFAULT now(),          -- [V11]
    UNIQUE (tool_id, version),                                        -- [DERIVED]
    CHECK (risk_level < 3 OR approval_required IS TRUE),              -- [V12] risk 3-4 need approval
    -- [DERIVED] v1.2 gate: "0 active tools lacking manifest/digest". A promoted
    -- version without a digest resolves to a mutable image at execution time.
    --
    -- The IS NOT NULL is load-bearing. `NULL ~ pattern` evaluates to NULL, not
    -- FALSE, and a CHECK constraint only rejects FALSE -- so the regexp alone
    -- would silently admit exactly the row it is meant to block.
    CHECK (promotion_stage <> 'promoted'
           OR (image_digest IS NOT NULL
               AND image_digest ~ '^sha256:[0-9a-f]{64}$')),
    -- [DERIVED] tenant-qualified key so children can reference (workspace_id, id)
    UNIQUE (workspace_id, id)
);

CREATE TABLE continuum.tool_executions (
    id                 uuid PRIMARY KEY,                              -- [V12]
    workspace_id       uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    tool_version_id    uuid NOT NULL,                                 -- [V12]
    run_id             uuid,                                          -- [V12]
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, tool_version_id)
        REFERENCES continuum.tool_versions (workspace_id, id),
    FOREIGN KEY (workspace_id, run_id)
        REFERENCES continuum.runs (workspace_id, id) ON DELETE SET NULL (run_id),
    idempotency_key    text NOT NULL,                                 -- [V12]
    status             text NOT NULL,                                 -- [DECISION]
    exit_code          integer,                                       -- [V12] ExecResult
    wall_ms            integer,                                       -- [V12]
    cpu_ms             integer,                                       -- [V12]
    max_rss_bytes      bigint,                                        -- [V12]
    stdout_artifact_id uuid,                                          -- [V12]
    stderr_artifact_id uuid,                                          -- [V12]
    approved_by        uuid REFERENCES continuum.users(id),           -- [V12] approval audit
    approved_at        timestamptz,                                   -- [V12]
    trace_id           char(32),                                      -- [V11]
    created_at         timestamptz NOT NULL DEFAULT now(),            -- [V11]
    UNIQUE (workspace_id, idempotency_key)   -- [DERIVED] enforces "0 duplicate effects"
);

-- [DERIVED] The CHECK on tool_versions records that approval is REQUIRED; it does
-- not require an approval to have happened before execution. v1.2's hard gate is
-- "risk-3/4 actions without approval = 0", which is a statement about
-- executions, not about manifests. A cross-table trigger is the only way to
-- express that in-schema.
CREATE OR REPLACE FUNCTION continuum.tool_execution_requires_approval()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    lvl smallint;
BEGIN
    SELECT risk_level INTO lvl
    FROM continuum.tool_versions
    WHERE id = NEW.tool_version_id;

    IF lvl >= 3 AND (NEW.approved_by IS NULL OR NEW.approved_at IS NULL) THEN
        RAISE EXCEPTION
            'risk-% tool execution requires a recorded approval', lvl
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER tool_executions_require_approval
    BEFORE INSERT OR UPDATE ON continuum.tool_executions
    FOR EACH ROW EXECUTE FUNCTION continuum.tool_execution_requires_approval();

-- ---------------------------------------------------------------------------
-- 11. Evaluations
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.evaluations (
    id            uuid PRIMARY KEY,                                   -- [V12]
    workspace_id  uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    suite         text NOT NULL,                                      -- [V12] suite names
    suite_version text NOT NULL,                                      -- [V12] evaluators versioned
    target_type   text NOT NULL,                                      -- [DERIVED]
    target_id     uuid NOT NULL,                                      -- [DERIVED]
    status        text NOT NULL DEFAULT 'pending',                    -- [DECISION]
    started_at    timestamptz,                                        -- [DECISION]
    completed_at  timestamptz,                                        -- [DECISION]
    created_at    timestamptz NOT NULL DEFAULT now(),                 -- [V11]
    -- [DERIVED] tenant-qualified key so children can reference (workspace_id, id)
    UNIQUE (workspace_id, id)
);

CREATE TABLE continuum.evaluation_results (
    id            uuid PRIMARY KEY,                                   -- [V12]
    evaluation_id uuid NOT NULL,                                      -- [V12]
    workspace_id  uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, evaluation_id)
        REFERENCES continuum.evaluations (workspace_id, id) ON DELETE CASCADE,
    case_id       text NOT NULL,                                      -- [DERIVED]
    passed        boolean NOT NULL,                                   -- [DECISION]
    score         double precision,                                   -- [V12] continuum_eval_score
    metric_name   text NOT NULL DEFAULT 'primary',                    -- [DECISION]
    detail        jsonb NOT NULL DEFAULT '{}'::jsonb,                 -- [DECISION]
    created_at    timestamptz NOT NULL DEFAULT now(),                 -- [V11]
    UNIQUE (evaluation_id, case_id, metric_name)                      -- [DERIVED]
);

-- ---------------------------------------------------------------------------
-- 12. Mutations
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.mutations (
    id             uuid PRIMARY KEY,                                  -- [V12]
    workspace_id   uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    class          continuum.mutation_class NOT NULL,                 -- [V12] verbatim
    parent_id      uuid,                                              -- [V12] lineage gate
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, parent_id)
        REFERENCES continuum.mutations (workspace_id, id),
    target_type    text NOT NULL,                                     -- [DERIVED]
    target_id      uuid NOT NULL,                                     -- [DERIVED]
    hypothesis     text NOT NULL,                                     -- [V12] versioned hypotheses
    stage          continuum.promotion_stage NOT NULL DEFAULT 'proposed',  -- [V12]
    git_ref        text,                                              -- [V12] Git owns evolution
    approved_by    uuid REFERENCES continuum.users(id),               -- [V12] human promotion only
    approved_at    timestamptz,                                       -- [V12]
    rolled_back_at timestamptz,                                       -- [V12]
    created_at     timestamptz NOT NULL DEFAULT now(),                -- [V11]
    CHECK (stage <> 'promoted' OR approved_by IS NOT NULL),  -- [DERIVED] no autonomous promotion
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),   -- [DERIVED] approval is atomic
    -- [DERIVED] tenant-qualified key so children can reference (workspace_id, id)
    UNIQUE (workspace_id, id)
);

CREATE TABLE continuum.mutation_evaluations (
    mutation_id        uuid NOT NULL,                                 -- [V12]
    evaluation_id      uuid NOT NULL,                                 -- [V12]
    workspace_id       uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, mutation_id)
        REFERENCES continuum.mutations (workspace_id, id) ON DELETE CASCADE,
    FOREIGN KEY (workspace_id, evaluation_id)
        REFERENCES continuum.evaluations (workspace_id, id) ON DELETE CASCADE,
    arm                text NOT NULL CHECK (arm IN ('control','variant')),  -- [DERIVED]
    quality_delta_pp   double precision,                              -- [V12] >= -0.5 pp
    quality_ci_low_pp  double precision,                              -- [V12] 95% CI bound
    quality_ci_high_pp double precision,                              -- [V12]
    cost_delta_pct     double precision,                              -- [V12] >= 10% reduction
    latency_delta_pct  double precision,                              -- [V12] >= 30% reduction
    created_at         timestamptz NOT NULL DEFAULT now(),            -- [V11]
    PRIMARY KEY (mutation_id, evaluation_id, arm)                     -- [DERIVED]
);

-- ---------------------------------------------------------------------------
-- 13. Artifacts                                  [V12] artifact manifest schema
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.artifacts (
    id                  uuid PRIMARY KEY,                             -- [V12] artifact_id
    workspace_id        uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    run_id              uuid,                                         -- [V12]
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, run_id)
        REFERENCES continuum.runs (workspace_id, id) ON DELETE SET NULL (run_id),
    kind                text NOT NULL,                                -- [V12]
    media_type          text NOT NULL,                                -- [V12]
    filename            text,                                         -- [V12] nullable
    byte_length         bigint NOT NULL CHECK (byte_length >= 0),     -- [V12] minimum 0
    sha256              char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),  -- [V12] verbatim
    storage_provider    text NOT NULL DEFAULT 's3' CHECK (storage_provider = 's3'),  -- [V12] const
    storage_bucket      text NOT NULL,                                -- [V12]
    storage_key         text NOT NULL,                                -- [V12]
    storage_version_id  text,                                         -- [V12] nullable
    encryption_mode     text NOT NULL DEFAULT 'SSE-KMS'
        CHECK (encryption_mode = 'SSE-KMS'),                          -- [V12] const
    kms_key_arn         text NOT NULL,                                -- [V12] required
    classification      continuum.artifact_classification NOT NULL,   -- [V12]
    retention_class     continuum.retention_class NOT NULL,           -- [V12]
    delete_after        timestamptz,                                  -- [V12] nullable
    -- [DECISION: ADR-0005] Store-side only. The v1.2 artifact manifest sets
    -- additionalProperties:false, so this cannot be a manifest field; it records
    -- that the OBJECT was expired from storage while the manifest row remains.
    -- Retaining the row is deliberate: ADR-0003 keeps domain rows, and a row
    -- pointing at removed content still truthfully records that the artifact
    -- existed and when its content went. It is also what stops a lifecycle job
    -- selecting the same artifact forever.
    content_deleted_at  timestamptz,                                  -- [DECISION: ADR-0005]
    producer_component  text NOT NULL,                                -- [V12]
    producer_version    text NOT NULL,                                -- [V12]
    parent_artifact_ids uuid[] NOT NULL DEFAULT '{}',                 -- [V12]
    metadata            continuum.jsonb_256k NOT NULL DEFAULT '{}'::jsonb,           -- [V12] [DERIVED bound]
    created_at          timestamptz NOT NULL DEFAULT now(),           -- [V12] required
    -- [DECISION: ADR-0005] The two classes that exist to prevent removal carry
    -- no expiry; the three bounded classes must carry one. Written as an
    -- explicit CASE rather than a boolean expression over NULLs: `delete_after
    -- IS NULL` inside an OR would let a NULL make the whole CHECK NULL, and
    -- CHECK rejects only FALSE. That exact three-valued trap has already been a
    -- defect in this file once.
    CONSTRAINT artifacts_retention_expiry_consistent CHECK (
        CASE
            WHEN retention_class IN ('immutable', 'legal_hold')
                THEN delete_after IS NULL
            ELSE delete_after IS NOT NULL
        END
    ),
    -- Content cannot be recorded as expired before it was due to expire.
    CONSTRAINT artifacts_expiry_precedes_removal CHECK (
        content_deleted_at IS NULL
        OR (delete_after IS NOT NULL AND content_deleted_at >= delete_after)
    )
);

CREATE INDEX artifacts_sha_idx ON continuum.artifacts (workspace_id, sha256);  -- [DERIVED]

-- ---------------------------------------------------------------------------
-- 14. Cost                                                 [V12] cost model
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.cost_events (
    id                    uuid PRIMARY KEY,                           -- [V12]
    workspace_id          uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
    run_id                uuid,                                       -- [V12]
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    FOREIGN KEY (workspace_id, run_id)
        REFERENCES continuum.runs (workspace_id, id) ON DELETE SET NULL (run_id),
    provider              text NOT NULL,                              -- [V12]
    sku                   text NOT NULL,                              -- [V12]
    component             text NOT NULL                               -- [V12] COGS components
        CHECK (component IN ('model','tool_api','temporal','eks',
                             'sandbox','db','s3','network','observability')),
    quantity              numeric(20,6) NOT NULL,                     -- [V12]
    unit                  text NOT NULL,                              -- [V12]
    unit_price            numeric(20,10) NOT NULL,                    -- [V12]
    cost_usd              numeric(14,6) NOT NULL,                     -- [V12]
    price_catalog_version text NOT NULL,                              -- [V12] versioned catalog
    occurred_at           timestamptz NOT NULL,                       -- [V12]
    created_at            timestamptz NOT NULL DEFAULT now()          -- [V11]
);

CREATE INDEX cost_events_run_idx ON continuum.cost_events (run_id);   -- [DERIVED]
CREATE INDEX cost_events_workspace_time_idx
    ON continuum.cost_events (workspace_id, occurred_at DESC);        -- [DERIVED]

-- ---------------------------------------------------------------------------
-- 15. Event store                       [V12] fields, [V11] run_events ancestor
-- ---------------------------------------------------------------------------

CREATE TABLE continuum.events (
    -- PROVENANCE NOTE. v1.2 supplies this table's FIELD NAMES only; it states
    -- no types, no nullability and no keys. Every column below is therefore
    -- [V12 name] + [DERIVED shape], except where v1.1's run_events ancestor
    -- supplies the shape directly, marked [V11 shape]. Tagging these
    -- declarations wholesale as [V12] would present inferred typing as
    -- recovered source, which is exactly what CONT-LOCAL-GOV-001 forbids.
    sequence            bigserial PRIMARY KEY,                        -- [V11 shape]
    event_id            uuid NOT NULL UNIQUE,                         -- [V12 name] [V11 shape]
    workspace_id        uuid NOT NULL REFERENCES continuum.workspaces(id),  -- [V12 name] [DERIVED shape]
    run_id              uuid,                                         -- [V12 name] [DERIVED shape]
    -- [DERIVED] tenant-qualified parent reference; see claim_evidence.
    -- NO ACTION rather than SET NULL: this table is append-only, and a
    -- SET NULL would issue the UPDATE that events_reject_mutation blocks.
    FOREIGN KEY (workspace_id, run_id)
        REFERENCES continuum.runs (workspace_id, id),
    event_type          text NOT NULL,                                -- [V12 name] [DERIVED shape]
    schema_version      integer NOT NULL,                             -- [V12 name] [V11 shape]
    aggregate_type      text NOT NULL,                                -- [V12 name] [DERIVED shape]
    aggregate_id        uuid NOT NULL,                                -- [V12 name] [DERIVED shape]
    causation_event_id  uuid,                                         -- [V12 name] [DERIVED shape]
    correlation_id      uuid,                                         -- [V12 name] [DERIVED shape]
    actor_type          text NOT NULL,                                -- [V12 name] [DERIVED shape]
    actor_id            uuid,                                         -- [V12 name] [DERIVED shape]
    trace_id            char(32),                                     -- [V12 name] [DERIVED shape]
    payload             continuum.jsonb_8k NOT NULL,                                 -- [V12 name] [V11 shape] [DECISION: ADR-0004] bound
    payload_artifact_id uuid,                                         -- [DERIVED] >256 KiB to S3
    previous_hash       char(64),                                     -- [V12 name] [DERIVED shape]
    -- NOT NULL is retained: BEFORE ROW triggers fire before constraints are
    -- checked, so the trigger always populates this, and the constraint still
    -- catches the case where the trigger is ever dropped.
    event_hash          char(64) NOT NULL,                            -- [V12 name] [DERIVED shape]
    -- [DECISION: ADR-0002] Identifies which canonicalisation produced
    -- event_hash. Set by the hash trigger, never defaulted, and itself part of
    -- the hashed form. Without it the byte layout is a one-way door: any later
    -- change would invalidate every chain ever written. With it, a verifier
    -- selects the layout the row was written under, so a future layout can be
    -- introduced for new events while old events still verify.
    hash_version        smallint NOT NULL,                            -- [DECISION: ADR-0002]
    occurred_at         timestamptz NOT NULL,                         -- [V12 name] [DERIVED shape]
    ingested_at         timestamptz NOT NULL DEFAULT now()            -- [V12 name] [DERIVED shape]
);

CREATE INDEX events_run_idx ON continuum.events (run_id, sequence);   -- [V11]
CREATE INDEX events_aggregate_idx
    ON continuum.events (workspace_id, aggregate_type, aggregate_id, sequence);  -- [DERIVED]

-- [DERIVED] Chain-head lookup. events_aggregate_idx cannot serve
-- `WHERE workspace_id = ? ORDER BY sequence DESC LIMIT 1` because
-- aggregate_type and aggregate_id sit between the two columns that matter, so
-- without this index an insert for a quiet workspace walks the global sequence
-- index back through unrelated history.
CREATE INDEX events_workspace_sequence_idx
    ON continuum.events (workspace_id, sequence DESC);

-- [DERIVED] The bigserial default is evaluated while the tuple is built, which
-- is BEFORE this table's BEFORE INSERT trigger runs and therefore outside the
-- per-workspace advisory lock. Two concurrent inserts could take sequence 1 and
-- 2, commit in the order 2 then 1, and leave sequence 1 chained to sequence 2 --
-- a chain that reads as broken when verified in sequence order. Dropping the
-- default moves allocation into the trigger, inside the lock, so the ordering
-- value and the chain head are decided in one critical section. The sequence
-- object itself is retained and still owned by the column.
ALTER TABLE continuum.events ALTER COLUMN sequence DROP DEFAULT;

-- [DECISION: ADR-0004] Event payload shape registry.
--
-- v1.2 prohibits raw prompts, raw source bodies, full personal data,
-- credentials, tokens, keys and private connector payloads from *trace*
-- attributes. Traces expire; this chain does not. The same content is therefore
-- kept out of events, and kept out structurally rather than by convention.
--
-- What this enforces and what it does not:
--
--   It CLOSES the payload shape. Every (event_type, schema_version) declares
--   the keys it may carry, and an unregistered key is rejected. Nobody can
--   smuggle a new field past review by writing it at runtime.
--
--   It FAILS CLOSED. An event_type with no registered schema is rejected
--   outright, so the catalogue is opt-in rather than opt-out.
--
--   It does NOT detect personal data semantically. Nothing in SQL can. A
--   registered key can still be filled with something it should not hold; what
--   this buys is that the set of keys is reviewed, bounded and testable, and
--   that bulk content cannot fit at all.
--
-- The production event catalogue is deliberately NOT seeded here. Naming the
-- real event types is a larger decision than this ADR; the registry ships empty
-- so that every type is registered deliberately. ADR-0004.
CREATE TABLE continuum.event_schemas (
    event_type     text NOT NULL,
    schema_version integer NOT NULL,
    allowed_keys   text[] NOT NULL
        CHECK (cardinality(allowed_keys) > 0),
    description    text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (event_type, schema_version)
);

-- [DECISION: ADR-0004] Not workspace-scoped, and therefore exempt from the RLS
-- requirement that covers every tenant table. The registry is a global contract:
-- a per-tenant event catalogue would let one tenant declare types the validator
-- applies differently for another. It holds type names and key names, no tenant
-- data. Writes belong to continuum_migration; continuum_app needs no grant
-- because events_check_payload reads it as SECURITY DEFINER.

COMMENT ON TABLE continuum.event_schemas IS
    'Closed key set per (event_type, schema_version). Events whose payload '
    'carries an unregistered key, or whose type is unregistered, are rejected.';

-- Named to sort before events_prepare_hash: PostgreSQL fires BEFORE triggers in
-- name order, so validation runs first and a rejected event never consumes a
-- sequence value or takes the chain lock.
CREATE OR REPLACE FUNCTION continuum.events_check_payload()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, continuum
AS $$
DECLARE
    permitted text[];
    offending text[];
BEGIN
    SELECT s.allowed_keys INTO permitted
      FROM continuum.event_schemas s
     WHERE s.event_type = NEW.event_type
       AND s.schema_version = NEW.schema_version;

    IF permitted IS NULL THEN
        RAISE EXCEPTION
            'no registered payload schema for event_type % version %',
            NEW.event_type, NEW.schema_version
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT array_agg(k) INTO offending
      FROM jsonb_object_keys(NEW.payload) AS k
     WHERE k <> ALL (permitted);

    IF offending IS NOT NULL THEN
        RAISE EXCEPTION
            'event payload carries unregistered key(s) % for % version %',
            offending, NEW.event_type, NEW.schema_version
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER events_check_payload
    BEFORE INSERT ON continuum.events
    FOR EACH ROW EXECUTE FUNCTION continuum.events_check_payload();

-- ---------------------------------------------------------------------------
-- Artifact retention                                                    [V12]
-- ---------------------------------------------------------------------------
--
-- v1.2 states the initial retention schedule directly:
--
--     ephemeral    7 days        immutable   policy-defined
--     standard    90 days        legal_hold  policy-defined
--     durable    365 days
--
-- and reserves S3 Object Lock for the AUDIT bucket alone, "only enabled after a
-- specific retention/legal decision". Object Lock is therefore not the control
-- that holds immutable and legal_hold artifacts; this store is. What follows
-- makes the schedule structural rather than a comment in a runbook.
--
-- Deletion here means the OBJECT in storage. The manifest row stays --
-- ADR-0003 keeps domain rows, and a row recording that content existed and when
-- it was expired is exactly the audit posture the rest of this schema takes.

-- [V12] the schedule above. NULL means the class does not expire on a timer.
CREATE OR REPLACE FUNCTION continuum.artifact_retention_days(
    class continuum.retention_class)
RETURNS integer
LANGUAGE sql IMMUTABLE PARALLEL SAFE
AS $$
    SELECT CASE class
        WHEN 'ephemeral' THEN 7
        WHEN 'standard'  THEN 90
        WHEN 'durable'   THEN 365
        ELSE NULL           -- immutable, legal_hold: policy-defined, no timer
    END;
$$;

-- [DECISION: ADR-0005] Derive delete_after from the class when the caller does
-- not supply one, so the schedule is applied by default rather than remembered.
-- A caller may still set an earlier or later date for a bounded class; what it
-- may not do is give a held class an expiry, which the CHECK refuses.
CREATE OR REPLACE FUNCTION continuum.artifacts_apply_retention()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    days integer := continuum.artifact_retention_days(NEW.retention_class);
BEGIN
    IF NEW.delete_after IS NULL AND days IS NOT NULL THEN
        NEW.delete_after := NEW.created_at + make_interval(days => days);
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER artifacts_apply_retention
    BEFORE INSERT ON continuum.artifacts
    FOR EACH ROW EXECUTE FUNCTION continuum.artifacts_apply_retention();

-- [DECISION: ADR-0005] Retention may be strengthened, never weakened.
--
-- This is the attack the schedule invites: an artifact under legal_hold cannot
-- be deleted, but nothing stops a caller relabelling it 'ephemeral' and waiting
-- seven days. continuum_app holds UPDATE on artifacts, so without this the hold
-- is advisory.
--
-- The comparison relies on the declared order of continuum.retention_class,
-- which assertion 25 pins to exactly the v1.2 list, so a reordering that would
-- silently invert this check fails there first.
--
-- Lifting a hold is deliberately NOT expressible through the application: it
-- requires the table owner, i.e. a migration, which is the auditable path.
CREATE OR REPLACE FUNCTION continuum.artifacts_retention_no_weakening()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.retention_class < OLD.retention_class THEN
        RAISE EXCEPTION
            'retention cannot be weakened: % -> %',
            OLD.retention_class, NEW.retention_class
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER artifacts_retention_no_weakening
    BEFORE UPDATE ON continuum.artifacts
    FOR EACH ROW EXECUTE FUNCTION continuum.artifacts_retention_no_weakening();

-- [DECISION: ADR-0005] The question a lifecycle job asks, answered by the
-- schema rather than by the job. A held artifact cannot appear here: the
-- predicate requires a delete_after, and the CHECK guarantees immutable and
-- legal_hold have none. A job that selects from this view cannot delete
-- something it was not allowed to delete, even if it is written carelessly.
CREATE OR REPLACE VIEW continuum.artifacts_due_for_expiry AS
    SELECT id, workspace_id, storage_bucket, storage_key, storage_version_id,
           retention_class, delete_after
      FROM continuum.artifacts
     WHERE delete_after IS NOT NULL
       AND delete_after <= now()
       AND content_deleted_at IS NULL;

COMMENT ON VIEW continuum.artifacts_due_for_expiry IS
    'Artifacts whose object may be removed from storage now. Structurally '
    'cannot include immutable or legal_hold: those carry no delete_after.';

-- [DERIVED] Server-side hash chain. v1.2 states that the previous_hash/
-- event_hash chain "allows Continuum to detect silent modification of audit
-- history" and requires a continuum_event_hash_failures_total metric, but does
-- not give the canonicalisation. Computing it in the database rather than the
-- application means no caller can write an event whose hash does not match its
-- own contents.
--
-- Five deliberate choices. The first two were learned from probing an
-- alternative implementation against PostgreSQL 18; the last two from review of
-- this implementation:
--
--   1. sha256() rather than pgcrypto's digest(). This function is SECURITY
--      DEFINER with a hardened search_path that excludes public; pgcrypto
--      installs digest() into public, so the two are mutually exclusive and
--      every insert fails. The builtin sha256(bytea) lives in pg_catalog, needs
--      no extension, and keeps the hardening intact.
--
--   2. The chain head is selected by `sequence`, the bigserial, not by
--      ingested_at. ingested_at defaults to now() -- the TRANSACTION timestamp
--      -- so every event written in one transaction ties, and ordering would
--      fall back to a random uuid. A tamper-evident ledger whose order is not
--      reconstructible is not doing its job.
--
--   3. `sequence` is allocated inside this function rather than by a column
--      default, and is itself hashed. Allocating it here puts it under the same
--      advisory lock as the chain-head read, so two concurrent writers cannot
--      interleave into a backward link; hashing it binds the ordering into the
--      chain, so events cannot be silently reordered afterwards either.
--
--   4. hash_version is written by this function and covered by the hash. The
--      canonical layout is otherwise a one-way door -- changing it after the
--      first event invalidates every chain. Recording the version per row makes
--      a future layout additive: new events are written under version 2 while
--      existing events still verify under version 1. Covering it by the hash
--      stops an attacker flipping the column to make a verifier apply the wrong
--      layout. See ADR-0002.
--
--   5. occurred_at is rendered as explicit UTC text. jsonb_build_object
--      serialises a timestamptz through the session TimeZone, so two writers
--      with different settings would hash the same instant differently and no
--      verifier could reproduce either hash from the stored row.
--
-- The canonical byte layout is fixed by ADR-0002 as version 1. It is no longer
-- a one-way door: hash_version records which layout each row was written under,
-- so a version 2 can be introduced without invalidating existing chains.
CREATE OR REPLACE FUNCTION continuum.events_prepare_hash()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, continuum
AS $$
DECLARE
    head_hash char(64);
    canonical jsonb;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(NEW.workspace_id::text, 0));

    -- Allocated here, not by a column default, so that the ordering value and
    -- the chain head below are chosen inside the same critical section.
    NEW.sequence := nextval('continuum.events_sequence_seq');

    SELECT e.event_hash INTO head_hash
      FROM continuum.events e
     WHERE e.workspace_id = NEW.workspace_id
     ORDER BY e.sequence DESC
     LIMIT 1;

    IF NEW.previous_hash IS NOT NULL
       AND NEW.previous_hash IS DISTINCT FROM head_hash THEN
        RAISE EXCEPTION 'previous_hash does not match the workspace chain head'
            USING ERRCODE = 'check_violation';
    END IF;

    NEW.previous_hash := head_hash;

    -- Written by the code that computes the hash, so the two can never
    -- disagree. Bump this constant and branch below to introduce a layout 2.
    NEW.hash_version := 1;

    canonical := jsonb_build_object(
        'hash_version',       NEW.hash_version,
        'sequence',           NEW.sequence,
        'event_id',           NEW.event_id,
        'workspace_id',       NEW.workspace_id,
        'run_id',             NEW.run_id,
        'event_type',         NEW.event_type,
        'schema_version',     NEW.schema_version,
        'aggregate_type',     NEW.aggregate_type,
        'aggregate_id',       NEW.aggregate_id,
        'causation_event_id', NEW.causation_event_id,
        'correlation_id',     NEW.correlation_id,
        'actor_type',         NEW.actor_type,
        'actor_id',           NEW.actor_id,
        'trace_id',           NEW.trace_id,
        'payload',            NEW.payload,
        'payload_artifact_id', NEW.payload_artifact_id,
        'previous_hash',      NEW.previous_hash,
        -- Rendered explicitly in UTC. jsonb_build_object would serialise a
        -- timestamptz through the *session* TimeZone, so the same instant would
        -- hash differently for two writers, and a later verifier could not
        -- reproduce the hash from the stored row.
        'occurred_at',
            to_char(NEW.occurred_at AT TIME ZONE 'UTC',
                    'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
    );

    NEW.event_hash := encode(sha256(convert_to(canonical::text, 'UTF8')), 'hex');
    RETURN NEW;
END;
$$;

CREATE TRIGGER events_prepare_hash
    BEFORE INSERT ON continuum.events
    FOR EACH ROW EXECUTE FUNCTION continuum.events_prepare_hash();

-- [V12] append-only for application roles; [DERIVED] enforcement mechanism
CREATE OR REPLACE FUNCTION continuum.events_reject_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'continuum.events is append-only (attempted %)', TG_OP;
END;
$$;

CREATE TRIGGER events_append_only
    BEFORE UPDATE OR DELETE ON continuum.events
    FOR EACH ROW EXECUTE FUNCTION continuum.events_reject_mutation();

-- [DERIVED] TRUNCATE bypasses row-level triggers entirely, so an append-only
-- guarantee built only from BEFORE UPDATE OR DELETE has a hole in it.
CREATE TRIGGER events_reject_truncate
    BEFORE TRUNCATE ON continuum.events
    FOR EACH STATEMENT EXECUTE FUNCTION continuum.events_reject_mutation();

REVOKE UPDATE, DELETE, TRUNCATE ON continuum.events FROM continuum_app;
GRANT INSERT, SELECT ON continuum.events TO continuum_app;
-- [DERIVED] table INSERT alone does not permit evaluating the bigserial default;
-- without sequence USAGE every application insert fails on permissions.
GRANT USAGE ON SEQUENCE continuum.events_sequence_seq TO continuum_app;

-- [DERIVED] Referencing-side indexes for the tenant-qualified foreign keys.
-- ON DELETE CASCADE and ON DELETE SET NULL make PostgreSQL find the children of
-- a deleted parent; without an index leading with the referencing columns that
-- search is a sequential scan of the child table. Nothing may delete a domain
-- row today (ADR-0003), so these buy nothing yet -- they exist so that the
-- referential actions already declared above are not a latent table scan.
CREATE INDEX evidence_run_idx        ON continuum.evidence (workspace_id, run_id);
CREATE INDEX claims_run_idx          ON continuum.claims (workspace_id, run_id);
CREATE INDEX memories_source_run_idx ON continuum.memories (workspace_id, source_run_id);
CREATE INDEX failures_run_idx        ON continuum.failures (workspace_id, run_id);
CREATE INDEX tool_executions_run_idx ON continuum.tool_executions (workspace_id, run_id);
CREATE INDEX artifacts_run_idx       ON continuum.artifacts (workspace_id, run_id);
CREATE INDEX mutation_evaluations_evaluation_idx
    ON continuum.mutation_evaluations (workspace_id, evaluation_id);

-- ---------------------------------------------------------------------------
-- 16. Row Level Security                                               [V12]
-- ---------------------------------------------------------------------------
--
-- [DERIVED] Each predicate calls the helper through a scalar subquery,
-- `(SELECT continuum.current_workspace_id())`, rather than calling it
-- directly. The function is STABLE, but a STABLE function written directly
-- into a policy qual is still re-evaluated per row; wrapping it makes the
-- planner hoist it into a one-time InitPlan. Same semantics, one call per
-- query instead of one per row scanned.

DO $$
DECLARE
    t text;
    tenant_tables text[] := ARRAY[
        'workspace_members','runs','agents','agent_versions','model_metrics',
        'evidence','claims','claim_evidence','memories','memory_embeddings',
        'memory_edges','failures','tools','tool_versions','tool_executions',
        'evaluations','evaluation_results','mutations','mutation_evaluations',
        'artifacts','cost_events','events'
    ];
BEGIN
    FOREACH t IN ARRAY tenant_tables LOOP
        EXECUTE format('ALTER TABLE continuum.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE continuum.%I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY %I ON continuum.%I '
            'USING (workspace_id = (SELECT continuum.current_workspace_id())) '
            'WITH CHECK (workspace_id = (SELECT continuum.current_workspace_id()))',
            t || '_tenant_isolation', t);
    END LOOP;
END
$$;

-- [DECISION: ADR-0006] agents and agent_versions once allowed
-- workspace_id IS NULL to mean a built-in shared by every tenant, and carried
-- a second policy admitting those rows on read. Both are gone: every
-- tenant-scoped row now names its workspace, so the disjunct
-- `OR workspace_id IS NULL` could never be true, and a policy clause that
-- cannot be true is decoration. See ADR-0006 for why the shared catalogue
-- was dropped rather than kept.

-- [DERIVED] workspaces is the tenant root: its own primary key is the tenant
-- discriminator, so it needs a policy on `id` rather than `workspace_id`.
ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE continuum.workspaces FORCE  ROW LEVEL SECURITY;
CREATE POLICY workspaces_tenant_isolation ON continuum.workspaces
    USING (id = (SELECT continuum.current_workspace_id()))
    WITH CHECK (id = (SELECT continuum.current_workspace_id()));

-- [DECISION] users and models are not workspace-scoped; governed by grants.
REVOKE ALL ON SCHEMA continuum FROM PUBLIC;
GRANT USAGE ON SCHEMA continuum TO continuum_app;

-- [DERIVED] Table privileges for the application role. Row Level Security
-- constrains WHICH rows a role may touch; it does not grant the privilege to
-- touch any. Without these grants continuum_app could not read or write 24 of
-- the 25 tables, every tenant policy below would be unreachable, and no test
-- that runs as a superuser would notice -- superusers bypass RLS entirely,
-- FORCE included, so the predicates are never evaluated.
--
-- [DECISION: ADR-0003] No role deletes domain rows. v1.2 is explicit that the
-- memory lifecycle is stateful invalidation, not removal --
--
--     durable -> invalidated -> superseded_by -> newer memory
--     "This preserves historical reasoning."
--
-- so hard deletion of a memory or a claim contradicts the stated design rather
-- than merely exceeding least privilege. continuum_app therefore holds
-- SELECT, INSERT, UPDATE and never DELETE, and continuum_maintenance holds no
-- table privileges at all: there is no demonstrated need for one, and a
-- privilege granted before a need is a privilege nobody has reasoned about.
--
-- The one deletion mechanism v1.2 does specify operates a layer down, on
-- artifacts in object storage, through retention_class and delete_after (see
-- continuum.artifacts). Two of its five classes -- immutable and legal_hold --
-- exist to prevent removal. That lifecycle is not implemented here; ADR-0003
-- records it as the work this decision defers to.
--
-- workspaces, users and models are read-only to the application: creating a
-- tenant or registering a model is an administrative act.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'workspace_members','runs','artifacts','agents','agent_versions',
        'model_metrics','evidence','claims','claim_evidence','memories',
        'memory_embeddings','memory_edges','failures','tools','tool_versions',
        'tool_executions','evaluations','evaluation_results','mutations',
        'mutation_evaluations','cost_events'
    ] LOOP
        EXECUTE format(
            'GRANT SELECT, INSERT, UPDATE ON continuum.%I TO continuum_app', t);
    END LOOP;

    FOREACH t IN ARRAY ARRAY['workspaces','users','models'] LOOP
        EXECUTE format('GRANT SELECT ON continuum.%I TO continuum_app', t);
    END LOOP;
END
$$;
GRANT USAGE, CREATE ON SCHEMA continuum TO continuum_migration;
GRANT USAGE ON SCHEMA continuum TO continuum_maintenance;
