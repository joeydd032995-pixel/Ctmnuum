# Column comparison (A = second opinion, B = derived)

## `agent_versions`  (A 15 cols, B 10 cols)
- only in A: context_policy, cost_per_task_usd, evaluation_score, git_commit_sha, model_policy, output_schema, parent_version_id, promotion_status, tool_permissions
- only in B: config, output_schema_id, prompt_artifact_id, status
- type/nullability differs: version (A text NOT NULL / B integer NOT NULL)

## `agents`  (A 9 cols, B 6 cols)
- only in A: agent_key, current_version_id, purpose, updated_at
- only in B: role
- type/nullability differs: —

## `artifacts`  (A 22 cols, B 23 cols)
- only in A: bucket, object_key, object_version_id
- only in B: content_deleted_at, storage_bucket, storage_key, storage_version_id
- type/nullability differs: classification (A text NOT NULL / B USER-DEFINED NOT NULL), retention_class (A text NOT NULL / B USER-DEFINED NOT NULL)

## `artifacts_due_for_expiry`  (A 0 cols, B 7 cols)
- present only in B

## `claim_evidence`  (A 6 cols, B 6 cols)
- only in A: relation
- only in B: stance
- type/nullability differs: weight (A numeric / B double precision)

## `claims`  (A 12 cols, B 12 cols)
- only in A: claim_text, claim_type, supersedes_claim_id, updated_at
- only in B: created_by_agent_version, statement, superseded_by, trace_id
- type/nullability differs: assumptions (A jsonb NOT NULL / B ARRAY NOT NULL), confidence (A numeric / B double precision NOT NULL), falsification_conditions (A jsonb NOT NULL / B ARRAY NOT NULL), status (A text NOT NULL / B USER-DEFINED NOT NULL)

## `cost_events`  (A 14 cols, B 13 cols)
- only in A: cost_type, currency, event_id, metadata, model_id, unit_cost_usd
- only in B: component, created_at, price_catalog_version, sku, unit_price
- type/nullability differs: provider (A text / B text NOT NULL)

## `evaluation_results`  (A 14 cols, B 9 cols)
- only in A: cost_usd, error_code, evidence_artifact_id, expected, latency_ms, observed, target_version
- only in B: detail, metric_name
- type/nullability differs: score (A numeric / B double precision)

## `evaluations`  (A 12 cols, B 10 cols)
- only in A: dataset_version, evaluation_key, rubric, thresholds
- only in B: started_at, suite
- type/nullability differs: target_id (A uuid / B uuid NOT NULL)

## `event_schemas`  (A 0 cols, B 5 cols)
- present only in B

## `events`  (A 17 cols, B 20 cols)
- only in A: —
- only in B: hash_version, payload_artifact_id, sequence
- type/nullability differs: actor_id (A text / B uuid), trace_id (A text / B character)

## `evidence`  (A 14 cols, B 14 cols)
- only in A: artifact_id, evidence_type, source_hash, source_title, source_uri, trust_level
- only in B: content_hash, payload_artifact_id, trace_id, trust_score, type, uri
- type/nullability differs: observed_at (A timestamp with time zone / B timestamp with time zone NOT NULL)

## `failures`  (A 15 cols, B 14 cols)
- only in A: detection_signal, failure_type, missed_signal, occurred_at, outcome, regression_test_ref, related_failure_ids, resolved_at, summary, task_family
- only in B: contributing_factors, created_at, expected_behavior, missed_signals, observed_failure, regression_test_id, severity, task_type, trace_id
- type/nullability differs: —

## `memories`  (A 20 cols, B 18 cols)
- only in A: confidence, last_verified_at, provenance, run_id, updated_at, utility_score
- only in B: search_tsv, source_run_id, trace_id, utility
- type/nullability differs: content (A text / B text NOT NULL), memory_type (A text NOT NULL / B USER-DEFINED NOT NULL), salience (A numeric / B double precision), status (A text NOT NULL / B USER-DEFINED NOT NULL)

## `memory_edges`  (A 9 cols, B 11 cols)
- only in A: confidence, relationship, source_memory_id, target_memory_id
- only in B: relation, source_id, source_type, target_id, target_type, weight
- type/nullability differs: —

## `memory_embeddings`  (A 8 cols, B 8 cols)
- only in A: —
- only in B: —
- type/nullability differs: —

## `model_metrics`  (A 16 cols, B 14 cols)
- only in A: calibration_score, ece, measured_from, measured_until, metrics, p50_latency_ms
- only in B: availability, calibration_error, window_end, window_start
- type/nullability differs: brier_score (A numeric / B double precision), sample_count (A bigint NOT NULL / B integer NOT NULL), success_rate (A numeric / B double precision)

## `models`  (A 9 cols, B 8 cols)
- only in A: model_family, workspace_id
- only in B: profile
- type/nullability differs: —

## `mutation_evaluations`  (A 14 cols, B 10 cols)
- only in A: confidence_interval, cost_delta, evidence_artifact_id, id, latency_delta, quality_delta, result, sample_size, security_findings, stage
- only in B: arm, cost_delta_pct, latency_delta_pct, quality_ci_high_pp, quality_ci_low_pp, quality_delta_pp
- type/nullability differs: evaluation_id (A uuid / B uuid NOT NULL)

## `mutations`  (A 16 cols, B 13 cols)
- only in A: baseline_metrics, baseline_version, candidate_metrics, candidate_version, created_by, decided_at, evidence, mutation_type, rationale, status
- only in B: approved_at, class, git_ref, hypothesis, parent_id, rolled_back_at, stage
- type/nullability differs: approved_by (A text / B uuid), target_id (A uuid / B uuid NOT NULL)

## `runs`  (A 18 cols, B 15 cols)
- only in A: actual_cost_usd, goal, idempotency_key, input_artifact_id, reasoning_depth, requested_by, result_artifact_id, updated_at, workflow_type, workflow_version
- only in B: created_by, deadline_at, depth, objective, token_budget, trace_id, workflow_run_id
- type/nullability differs: status (A text NOT NULL / B USER-DEFINED NOT NULL)

## `tool_executions`  (A 16 cols, B 16 cols)
- only in A: completed_at, error_code, input_artifact_id, input_hash, output_artifact_id, output_hash, resource_usage, started_at
- only in B: approved_at, approved_by, cpu_ms, max_rss_bytes, stderr_artifact_id, stdout_artifact_id, trace_id, wall_ms
- type/nullability differs: idempotency_key (A text / B text NOT NULL)

## `tool_versions`  (A 17 cols, B 19 cols)
- only in A: approval_policy, idempotency, manifest, promotion_status, resource_limits, source_commit_sha, source_hash
- only in B: approval_required, idempotency_required, idempotency_strategy, image_digest, manifest_hash, promotion_stage, provenance, resources, reversible
- type/nullability differs: side_effect (A text NOT NULL / B USER-DEFINED NOT NULL)

## `tools`  (A 8 cols, B 6 cols)
- only in A: current_version_id, tool_key, updated_at
- only in B: name
- type/nullability differs: —

## `users`  (A 6 cols, B 6 cols)
- only in A: —
- only in B: —
- type/nullability differs: email (A text NOT NULL / B USER-DEFINED NOT NULL)

## `workspace_members`  (A 7 cols, B 4 cols)
- only in A: id, joined_at, status
- only in B: —
- type/nullability differs: —

## `workspaces`  (A 8 cols, B 6 cols)
- only in A: plan_code, settings, slug
- only in B: plan_tier
- type/nullability differs: —

# Foreign-key delete rules

- A: 58 foreign keys, 31 with ON DELETE CASCADE
  - cascading FKs declared on `events`: 2
- B: 48 foreign keys, 31 with ON DELETE CASCADE
  - cascading FKs declared on `events`: 1

# Policies on `models`

- A: `models_tenant_policy` ALL USING `((workspace_id IS NULL) OR (workspace_id = continuum.current_workspace_id()))`
