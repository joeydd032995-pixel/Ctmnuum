-- Continuum v1.2 Core PostgreSQL Artifact
-- PostgreSQL 18 baseline; pgvector required.
-- Source-defined table inventory: 25 tables named in the v1.2 specification.
-- IMPORTANT: v1.2 explicitly names the table inventory and gives detailed DDL for
-- memory_embeddings plus the event field contract. Column definitions for the
-- other tables below are implementation-complete proposed contracts, not verbatim
-- source DDL. See continuum_v1_2_core.yaml for provenance and design annotations.

BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS continuum;

CREATE OR REPLACE FUNCTION continuum.current_workspace_id()
RETURNS uuid
LANGUAGE sql
STABLE
AS $$
  SELECT NULLIF(current_setting('app.workspace_id', true), '')::uuid
$$;

CREATE OR REPLACE FUNCTION continuum.current_user_id()
RETURNS uuid
LANGUAGE sql
STABLE
AS $$
  SELECT NULLIF(current_setting('app.user_id', true), '')::uuid
$$;

-- 1. users
CREATE TABLE continuum.users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text NOT NULL,
  display_name text,
  status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('active','suspended','deleted')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (email)
);

-- 2. workspaces
CREATE TABLE continuum.workspaces (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  slug text NOT NULL UNIQUE,
  plan_code text NOT NULL DEFAULT 'personal',
  status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('active','suspended','closed')),
  settings jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- 3. workspace_members
CREATE TABLE continuum.workspace_members (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  user_id uuid NOT NULL REFERENCES continuum.users(id) ON DELETE CASCADE,
  role text NOT NULL CHECK (role IN ('owner','admin','member','viewer')),
  status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('active','invited','suspended','removed')),
  joined_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, user_id),
  UNIQUE (workspace_id, id)
);

-- 4. runs
CREATE TABLE continuum.runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  requested_by uuid REFERENCES continuum.users(id) ON DELETE SET NULL,
  goal text NOT NULL,
  status text NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued','running','waiting_approval','succeeded','failed','cancelled')),
  reasoning_depth text NOT NULL DEFAULT 'standard'
    CHECK (reasoning_depth IN ('fast','standard','deep','critical')),
  workflow_id text,
  workflow_type text,
  workflow_version text,
  idempotency_key text,
  input_artifact_id uuid,
  result_artifact_id uuid,
  budget_usd numeric(14,6) CHECK (budget_usd IS NULL OR budget_usd >= 0),
  actual_cost_usd numeric(14,6) NOT NULL DEFAULT 0 CHECK (actual_cost_usd >= 0),
  started_at timestamptz,
  completed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, id),
  UNIQUE (workspace_id, idempotency_key)
);

-- 5. artifacts
CREATE TABLE continuum.artifacts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  run_id uuid,
  kind text NOT NULL,
  media_type text NOT NULL,
  filename text,
  byte_length bigint NOT NULL CHECK (byte_length >= 0),
  sha256 char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  storage_provider text NOT NULL DEFAULT 's3' CHECK (storage_provider = 's3'),
  bucket text NOT NULL,
  object_key text NOT NULL,
  object_version_id text,
  encryption_mode text NOT NULL DEFAULT 'SSE-KMS' CHECK (encryption_mode = 'SSE-KMS'),
  kms_key_arn text NOT NULL,
  classification text NOT NULL CHECK (classification IN ('public','internal','confidential','restricted')),
  retention_class text NOT NULL CHECK (retention_class IN ('ephemeral','standard','durable','immutable','legal_hold')),
  delete_after timestamptz,
  producer_component text NOT NULL,
  producer_version text NOT NULL,
  parent_artifact_ids uuid[] NOT NULL DEFAULT '{}',
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, id),
  UNIQUE (workspace_id, sha256, object_version_id),
  FOREIGN KEY (workspace_id, run_id) REFERENCES continuum.runs(workspace_id, id)
);

-- 6. agents
CREATE TABLE continuum.agents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  agent_key text NOT NULL,
  name text NOT NULL,
  purpose text NOT NULL,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled','retired')),
  current_version_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, agent_key),
  UNIQUE (workspace_id, id)
);

-- 7. models
CREATE TABLE continuum.models (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  provider text NOT NULL,
  model_id text NOT NULL,
  snapshot_id text,
  model_family text,
  capabilities jsonb NOT NULL DEFAULT '{}'::jsonb,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','shadow','disabled','retired')),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE NULLS NOT DISTINCT (workspace_id, provider, model_id, snapshot_id),
  UNIQUE (workspace_id, id)
);

-- 8. agent_versions
CREATE TABLE continuum.agent_versions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  agent_id uuid NOT NULL,
  version text NOT NULL,
  parent_version_id uuid,
  prompt_hash char(64) NOT NULL CHECK (prompt_hash ~ '^[0-9a-f]{64}$'),
  model_policy jsonb NOT NULL,
  context_policy jsonb NOT NULL DEFAULT '{}'::jsonb,
  tool_permissions jsonb NOT NULL DEFAULT '[]'::jsonb,
  output_schema jsonb NOT NULL,
  git_commit_sha text,
  evaluation_score numeric(8,6),
  cost_per_task_usd numeric(14,6),
  promotion_status text NOT NULL DEFAULT 'candidate'
    CHECK (promotion_status IN ('candidate','tested','shadow','canary','approved','promoted','rolled_back','rejected')),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, id),
  UNIQUE (workspace_id, agent_id, version),
  FOREIGN KEY (workspace_id, agent_id) REFERENCES continuum.agents(workspace_id, id),
  FOREIGN KEY (workspace_id, parent_version_id) REFERENCES continuum.agent_versions(workspace_id, id)
);

ALTER TABLE continuum.agents
  ADD CONSTRAINT agents_current_version_fk
  FOREIGN KEY (workspace_id, current_version_id)
  REFERENCES continuum.agent_versions(workspace_id, id)
  DEFERRABLE INITIALLY DEFERRED;

-- 9. model_metrics
CREATE TABLE continuum.model_metrics (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  model_id uuid NOT NULL,
  task_family text NOT NULL,
  sample_count bigint NOT NULL DEFAULT 0 CHECK (sample_count >= 0),
  success_rate numeric(8,6),
  calibration_score numeric(8,6),
  brier_score numeric(8,6),
  ece numeric(8,6),
  p50_latency_ms integer,
  p95_latency_ms integer,
  mean_cost_usd numeric(14,6),
  measured_from timestamptz NOT NULL,
  measured_until timestamptz NOT NULL,
  metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (measured_until >= measured_from),
  FOREIGN KEY (model_id) REFERENCES continuum.models(id)
);

-- 10. evidence
CREATE TABLE continuum.evidence (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  run_id uuid,
  evidence_type text NOT NULL
    CHECK (evidence_type IN ('user','first_party','verified_connector','public_source','experiment','tool_result')),
  source_uri text,
  source_title text,
  source_hash char(64),
  artifact_id uuid,
  observed_at timestamptz,
  valid_from timestamptz,
  valid_until timestamptz,
  trust_level numeric(5,4) CHECK (trust_level BETWEEN 0 AND 1),
  payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, id),
  FOREIGN KEY (workspace_id, run_id) REFERENCES continuum.runs(workspace_id, id),
  FOREIGN KEY (workspace_id, artifact_id) REFERENCES continuum.artifacts(workspace_id, id),
  CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from)
);

-- 11. claims
CREATE TABLE continuum.claims (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  run_id uuid,
  claim_text text NOT NULL,
  claim_type text NOT NULL DEFAULT 'factual',
  status text NOT NULL DEFAULT 'unverified'
    CHECK (status IN ('supported','contested','inferred','unverified','falsified')),
  confidence numeric(5,4) CHECK (confidence BETWEEN 0 AND 1),
  assumptions jsonb NOT NULL DEFAULT '[]'::jsonb,
  falsification_conditions jsonb NOT NULL DEFAULT '[]'::jsonb,
  supersedes_claim_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, id),
  FOREIGN KEY (workspace_id, run_id) REFERENCES continuum.runs(workspace_id, id),
  FOREIGN KEY (workspace_id, supersedes_claim_id) REFERENCES continuum.claims(workspace_id, id)
);

-- 12. claim_evidence
CREATE TABLE continuum.claim_evidence (
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  claim_id uuid NOT NULL,
  evidence_id uuid NOT NULL,
  relation text NOT NULL CHECK (relation IN ('supports','opposes','qualifies')),
  weight numeric(5,4) CHECK (weight BETWEEN 0 AND 1),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, claim_id, evidence_id, relation),
  FOREIGN KEY (workspace_id, claim_id) REFERENCES continuum.claims(workspace_id, id) ON DELETE CASCADE,
  FOREIGN KEY (workspace_id, evidence_id) REFERENCES continuum.evidence(workspace_id, id) ON DELETE CASCADE
);

-- 13. memories
CREATE TABLE continuum.memories (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  run_id uuid,
  memory_type text NOT NULL
    CHECK (memory_type IN ('working','episodic','semantic','procedural','failure')),
  status text NOT NULL DEFAULT 'candidate'
    CHECK (status IN ('temporary','candidate','validated','durable','invalidated','superseded')),
  content text,
  content_artifact_id uuid,
  content_hash char(64) NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
  confidence numeric(5,4) CHECK (confidence BETWEEN 0 AND 1),
  salience numeric(5,4) CHECK (salience BETWEEN 0 AND 1),
  utility_score numeric(5,4) CHECK (utility_score BETWEEN 0 AND 1),
  freshness_class text NOT NULL DEFAULT 'dynamic'
    CHECK (freshness_class IN ('highly_dynamic','dynamic','slow_changing','stable')),
  valid_from timestamptz,
  valid_until timestamptz,
  last_verified_at timestamptz,
  invalidated_at timestamptz,
  superseded_by uuid,
  provenance jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, id),
  FOREIGN KEY (workspace_id, run_id) REFERENCES continuum.runs(workspace_id, id),
  FOREIGN KEY (workspace_id, content_artifact_id) REFERENCES continuum.artifacts(workspace_id, id),
  FOREIGN KEY (workspace_id, superseded_by) REFERENCES continuum.memories(workspace_id, id),
  CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from),
  CHECK (content IS NOT NULL OR content_artifact_id IS NOT NULL)
);

-- 14. memory_embeddings (source supplies the detailed 512-dimensional contract)
CREATE TABLE continuum.memory_embeddings (
  memory_id uuid NOT NULL,
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  embedding_model text NOT NULL,
  embedding_version text NOT NULL DEFAULT 'v1',
  dimensions smallint NOT NULL DEFAULT 512 CHECK (dimensions = 512),
  source_content_hash char(64) NOT NULL,
  embedding vector(512) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (memory_id, embedding_model, embedding_version),
  FOREIGN KEY (workspace_id, memory_id) REFERENCES continuum.memories(workspace_id, id) ON DELETE CASCADE
);

-- 15. memory_edges
CREATE TABLE continuum.memory_edges (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  source_memory_id uuid NOT NULL,
  target_memory_id uuid NOT NULL,
  relationship text NOT NULL,
  confidence numeric(5,4) CHECK (confidence BETWEEN 0 AND 1),
  valid_from timestamptz,
  valid_until timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, source_memory_id, target_memory_id, relationship),
  FOREIGN KEY (workspace_id, source_memory_id) REFERENCES continuum.memories(workspace_id, id) ON DELETE CASCADE,
  FOREIGN KEY (workspace_id, target_memory_id) REFERENCES continuum.memories(workspace_id, id) ON DELETE CASCADE,
  CHECK (source_memory_id <> target_memory_id),
  CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from)
);

-- 16. failures
CREATE TABLE continuum.failures (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  run_id uuid,
  task_family text,
  failure_type text NOT NULL,
  summary text NOT NULL,
  root_cause text,
  missed_signal text,
  corrective_rule text,
  detection_signal jsonb NOT NULL DEFAULT '{}'::jsonb,
  regression_test_ref text,
  related_failure_ids uuid[] NOT NULL DEFAULT '{}',
  outcome text NOT NULL DEFAULT 'open'
    CHECK (outcome IN ('open','mitigated','resolved','reopened')),
  occurred_at timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz,
  FOREIGN KEY (workspace_id, run_id) REFERENCES continuum.runs(workspace_id, id)
);

-- 17. tools
CREATE TABLE continuum.tools (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  tool_key text NOT NULL,
  purpose text NOT NULL,
  current_version_id uuid,
  status text NOT NULL DEFAULT 'quarantined'
    CHECK (status IN ('generated','quarantined','tested','shadow','canary','approved','promoted','disabled','rejected')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, tool_key),
  UNIQUE (workspace_id, id)
);

-- 18. tool_versions
CREATE TABLE continuum.tool_versions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  tool_id uuid NOT NULL,
  version text NOT NULL,
  source_commit_sha text,
  source_hash char(64) NOT NULL CHECK (source_hash ~ '^[0-9a-f]{64}$'),
  manifest jsonb NOT NULL,
  input_schema jsonb NOT NULL,
  output_schema jsonb NOT NULL,
  risk_level smallint NOT NULL CHECK (risk_level BETWEEN 0 AND 4),
  side_effect text NOT NULL
    CHECK (side_effect IN ('none','internal_write','reversible_external_write','irreversible_external_write')),
  idempotency jsonb NOT NULL,
  permissions jsonb NOT NULL,
  resource_limits jsonb NOT NULL,
  approval_policy jsonb NOT NULL,
  promotion_status text NOT NULL DEFAULT 'quarantined'
    CHECK (promotion_status IN ('quarantined','tested','shadow','canary','approved','promoted','rolled_back','rejected')),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, id),
  UNIQUE (workspace_id, tool_id, version),
  FOREIGN KEY (workspace_id, tool_id) REFERENCES continuum.tools(workspace_id, id)
);

ALTER TABLE continuum.tools
  ADD CONSTRAINT tools_current_version_fk
  FOREIGN KEY (workspace_id, current_version_id)
  REFERENCES continuum.tool_versions(workspace_id, id)
  DEFERRABLE INITIALLY DEFERRED;

-- 19. tool_executions
CREATE TABLE continuum.tool_executions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  run_id uuid,
  tool_version_id uuid NOT NULL,
  idempotency_key text,
  status text NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued','running','succeeded','failed','denied','cancelled')),
  input_artifact_id uuid,
  output_artifact_id uuid,
  input_hash char(64),
  output_hash char(64),
  started_at timestamptz,
  completed_at timestamptz,
  exit_code integer,
  error_code text,
  resource_usage jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, id),
  UNIQUE (workspace_id, idempotency_key),
  FOREIGN KEY (workspace_id, run_id) REFERENCES continuum.runs(workspace_id, id),
  FOREIGN KEY (workspace_id, tool_version_id) REFERENCES continuum.tool_versions(workspace_id, id),
  FOREIGN KEY (workspace_id, input_artifact_id) REFERENCES continuum.artifacts(workspace_id, id),
  FOREIGN KEY (workspace_id, output_artifact_id) REFERENCES continuum.artifacts(workspace_id, id)
);

-- 20. evaluations
CREATE TABLE continuum.evaluations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  evaluation_key text NOT NULL,
  target_type text NOT NULL,
  target_id uuid,
  suite_version text NOT NULL,
  dataset_version text NOT NULL,
  rubric jsonb NOT NULL,
  thresholds jsonb NOT NULL DEFAULT '{}'::jsonb,
  status text NOT NULL DEFAULT 'planned'
    CHECK (status IN ('planned','running','passed','failed','cancelled')),
  created_at timestamptz NOT NULL DEFAULT now(),
  completed_at timestamptz,
  UNIQUE (workspace_id, evaluation_key, suite_version)
);

-- 21. evaluation_results
CREATE TABLE continuum.evaluation_results (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  evaluation_id uuid NOT NULL,
  case_id text NOT NULL,
  target_version text,
  score numeric(8,6),
  passed boolean NOT NULL,
  observed jsonb NOT NULL DEFAULT '{}'::jsonb,
  expected jsonb NOT NULL DEFAULT '{}'::jsonb,
  evidence_artifact_id uuid,
  latency_ms integer,
  cost_usd numeric(14,6),
  error_code text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, id),
  UNIQUE (workspace_id, evaluation_id, case_id),
  FOREIGN KEY (workspace_id, evaluation_id) REFERENCES continuum.evaluations(workspace_id, id) ON DELETE CASCADE,
  FOREIGN KEY (workspace_id, evidence_artifact_id) REFERENCES continuum.artifacts(workspace_id, id)
);

-- 22. mutations
CREATE TABLE continuum.mutations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  mutation_type text NOT NULL
    CHECK (mutation_type IN ('agent','prompt','tool','workflow','retrieval','model_route','policy','context_budget')),
  target_type text NOT NULL,
  target_id uuid,
  baseline_version text,
  candidate_version text,
  rationale text NOT NULL,
  evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
  baseline_metrics jsonb NOT NULL,
  candidate_metrics jsonb,
  status text NOT NULL DEFAULT 'proposed'
    CHECK (status IN ('proposed','evaluating','shadow','canary','approved','promoted','rolled_back','rejected')),
  created_by text NOT NULL,
  approved_by text,
  created_at timestamptz NOT NULL DEFAULT now(),
  decided_at timestamptz,
  UNIQUE (workspace_id, id)
);

-- 23. mutation_evaluations
CREATE TABLE continuum.mutation_evaluations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  mutation_id uuid NOT NULL,
  evaluation_id uuid,
  stage text NOT NULL CHECK (stage IN ('historical','adversarial','shadow','canary','rollback')),
  sample_size integer NOT NULL DEFAULT 0 CHECK (sample_size >= 0),
  quality_delta numeric(10,6),
  cost_delta numeric(10,6),
  latency_delta numeric(10,6),
  confidence_interval jsonb,
  security_findings jsonb NOT NULL DEFAULT '[]'::jsonb,
  result text NOT NULL CHECK (result IN ('pass','fail','inconclusive')),
  evidence_artifact_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (workspace_id, mutation_id) REFERENCES continuum.mutations(workspace_id, id) ON DELETE CASCADE,
  FOREIGN KEY (workspace_id, evaluation_id) REFERENCES continuum.evaluations(workspace_id, id),
  FOREIGN KEY (workspace_id, evidence_artifact_id) REFERENCES continuum.artifacts(workspace_id, id)
);

-- 24. events (append-only application event store; hash chain fields are source-defined)
CREATE TABLE continuum.events (
  event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  run_id uuid,
  event_type text NOT NULL,
  schema_version integer NOT NULL CHECK (schema_version > 0),
  aggregate_type text NOT NULL,
  aggregate_id uuid NOT NULL,
  causation_event_id uuid,
  correlation_id uuid,
  actor_type text NOT NULL,
  actor_id text,
  trace_id text,
  payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  previous_hash char(64),
  event_hash char(64) NOT NULL CHECK (event_hash ~ '^[0-9a-f]{64}$'),
  occurred_at timestamptz NOT NULL,
  ingested_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, event_id),
  FOREIGN KEY (workspace_id, run_id) REFERENCES continuum.runs(workspace_id, id),
  FOREIGN KEY (workspace_id, causation_event_id) REFERENCES continuum.events(workspace_id, event_id),
  CHECK (previous_hash IS NULL OR previous_hash ~ '^[0-9a-f]{64}$')
);

-- 25. cost_events
CREATE TABLE continuum.cost_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES continuum.workspaces(id) ON DELETE CASCADE,
  run_id uuid,
  event_id uuid,
  cost_type text NOT NULL
    CHECK (cost_type IN ('model_inference','tool_api','sandbox_compute','workflow','storage','network','other')),
  provider text,
  model_id text,
  quantity numeric(20,8) NOT NULL DEFAULT 0,
  unit text NOT NULL,
  unit_cost_usd numeric(18,10),
  cost_usd numeric(14,8) NOT NULL CHECK (cost_usd >= 0),
  currency char(3) NOT NULL DEFAULT 'USD' CHECK (currency = 'USD'),
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  occurred_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (workspace_id, run_id) REFERENCES continuum.runs(workspace_id, id),
  FOREIGN KEY (workspace_id, event_id) REFERENCES continuum.events(workspace_id, event_id)
);

-- Add vector and retrieval indexes.
CREATE INDEX memory_embeddings_hnsw_cosine_idx
  ON continuum.memory_embeddings USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);
CREATE INDEX memories_workspace_status_idx ON continuum.memories(workspace_id, status, created_at DESC);
CREATE INDEX memories_fts_idx ON continuum.memories USING gin (to_tsvector('simple', coalesce(content, '')));
CREATE INDEX claims_workspace_status_idx ON continuum.claims(workspace_id, status);
CREATE INDEX evidence_workspace_observed_idx ON continuum.evidence(workspace_id, observed_at DESC);
CREATE INDEX events_workspace_aggregate_idx ON continuum.events(workspace_id, aggregate_type, aggregate_id, occurred_at);
CREATE INDEX events_workspace_run_idx ON continuum.events(workspace_id, run_id, occurred_at);
CREATE INDEX cost_events_workspace_time_idx ON continuum.cost_events(workspace_id, occurred_at DESC);
CREATE INDEX runs_workspace_created_idx ON continuum.runs(workspace_id, created_at DESC);
CREATE INDEX tool_executions_workspace_status_idx ON continuum.tool_executions(workspace_id, status, created_at DESC);

-- Tenant RLS. Users are scoped through app.user_id; workspace-owned records use app.workspace_id.
ALTER TABLE continuum.workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE continuum.workspaces FORCE ROW LEVEL SECURITY;
CREATE POLICY workspaces_tenant_policy ON continuum.workspaces
  USING (id = continuum.current_workspace_id())
  WITH CHECK (id = continuum.current_workspace_id());

ALTER TABLE continuum.workspace_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE continuum.workspace_members FORCE ROW LEVEL SECURITY;
CREATE POLICY workspace_members_tenant_policy ON continuum.workspace_members
  USING (workspace_id = continuum.current_workspace_id())
  WITH CHECK (workspace_id = continuum.current_workspace_id());

ALTER TABLE continuum.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE continuum.users FORCE ROW LEVEL SECURITY;
CREATE POLICY users_self_policy ON continuum.users
  USING (id = continuum.current_user_id())
  WITH CHECK (id = continuum.current_user_id());

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'runs','artifacts','agents','agent_versions','model_metrics','evidence','claims',
    'claim_evidence','memories','memory_embeddings','memory_edges','failures','tools',
    'tool_versions','tool_executions','evaluations','evaluation_results','mutations',
    'mutation_evaluations','events','cost_events'
  ]
  LOOP
    EXECUTE format('ALTER TABLE continuum.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE continuum.%I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format(
      'CREATE POLICY %I ON continuum.%I USING (workspace_id = continuum.current_workspace_id()) WITH CHECK (workspace_id = continuum.current_workspace_id())',
      t || '_tenant_policy', t
    );
  END LOOP;
END $$;

-- Global model catalogue rows (workspace_id IS NULL) are visible in every workspace;
-- workspace-specific rows remain tenant-scoped.
ALTER TABLE continuum.models ENABLE ROW LEVEL SECURITY;
ALTER TABLE continuum.models FORCE ROW LEVEL SECURITY;
CREATE POLICY models_tenant_policy ON continuum.models
  USING (workspace_id IS NULL OR workspace_id = continuum.current_workspace_id())
  WITH CHECK (workspace_id IS NULL OR workspace_id = continuum.current_workspace_id());

-- Application roles should receive SELECT/INSERT/UPDATE only where appropriate.
-- Do not grant BYPASSRLS. Grant SELECT/INSERT on events, but no UPDATE/DELETE to app roles.
-- Migration/maintenance roles must be distinct from runtime roles.
COMMENT ON TABLE continuum.events IS 'Append-only event ledger. Application roles must not UPDATE or DELETE; hash chain is computed and verified by trusted event writer.';
COMMENT ON TABLE continuum.artifacts IS 'S3 object metadata only; payloads above 256 KiB remain in S3 and are referenced by UUID and SHA-256.';
COMMENT ON TABLE continuum.memory_embeddings IS 'Versioned embedding profiles; re-embedding never changes memory identity.';

COMMIT;
