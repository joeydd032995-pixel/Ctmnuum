# Continuum v1.2 Implementation Specification and Phase-Gated Execution Plan

## Executive summary

Continuum v1.2 retains the central architectural principles established in the v1.1 reference architecture—durable state outside the model, explicit claim/evidence provenance, append-only history, persistent failure learning, calibrated competence, controlled tool creation, and evaluated rather than silent self-improvement. fileciteturn0file0

The principal refinement is that the architecture is now **implementation-oriented rather than conceptual**:

```mermaid
flowchart TB
    U[User / API] --> G[Continuum Gateway]
    G --> T[Temporal Cloud]
    T --> R[Resource + Economic Router]
    R --> EKS[Amazon EKS Compute Plane]

    EKS --> IW[Interactive Workers]
    EKS --> BW[Batch / Memory Workers]
    EKS --> EW[Evaluation / Watcher Workers]
    EKS --> AB[Action Broker]
    EKS --> SB[Sandbox Broker]

    IW --> PG[(Neon PostgreSQL + pgvector)]
    BW --> PG
    EW --> PG
    AB --> PG

    IW --> S3[(Amazon S3)]
    BW --> S3
    SB --> S3

    AB --> EXT[Approved External Services]
    SB --> FC[Dedicated Firecracker-class Hosts]

    EKS --> OT[OpenTelemetry Collector]
    T --> OT
    OT --> OBS[Observability Backend]

    PG --> ME[Mutation Engine]
    ME --> GIT[Git Branch / PR]
    GIT --> CI[CI + Evals]
    CI --> EKS
```

The durable ownership boundaries are:

| Layer | Production source of truth |
|---|---|
| **Cognitive/system state** | Neon PostgreSQL |
| **Semantic retrieval** | pgvector + PostgreSQL FTS |
| **Large artifacts** | Amazon S3 |
| **Executable evolution** | Git |
| **Durable execution state** | Temporal Cloud |
| **Disposable compute** | Amazon EKS |
| **Ephemeral acceleration** | Redis/Valkey |
| **Telemetry** | OpenTelemetry |
| **High-risk execution** | Firecracker-class sandbox hosts |
| **External side effects** | Action Broker |
| **Economic decisions** | Resource/Economic Router + cost ledger |

That separation is intentional. Temporal is built for durable execution rather than being the application database, and its workflow model is well matched to crash recovery, retries, timers, approvals, and long-running processes. citeturn1search0turn15search5 Kubernetes is the compute scheduler, while PostgreSQL/S3 remain outside the disposable compute plane.

The Kubernetes recommendation is strengthened by current EKS capabilities. Amazon EKS supports Kubernetes 1.36; EKS Pod Identity is designed for workload-to-IAM-role association using temporary credentials, AWS recommends Spot capacity for interruption-tolerant/stateless workloads rather than critical stateful workloads, and the VPC CNI can enforce network-policy startup in strict mode. citeturn10search0turn18search2turn18search0turn18search1

The Temporal design also incorporates capabilities that materially improve Continuum: Task Queue Priority & Fairness, Worker Versioning, Worker Controller for Kubernetes workloads, OpenMetrics, and Cloud HA are now available as mature platform capabilities; newer serverless-worker and External Storage features remain preview-class and therefore are **not** v1.2 production dependencies. citeturn2search0turn2search2turn2search3turn2search1

The implementation should be executed in seven hard-gated phases:

```mermaid
timeline
    title Continuum v1.2 gated implementation
    Foundation : EKS, PostgreSQL, Temporal, S3, CI, OTel
    Persistent reasoning : agents, claims, evidence, planner, synthesis
    Memory : embeddings, hybrid retrieval, failure memory
    Reliability : falsification, Watcher, calibration, chaos/evals
    Actions : tools, approvals, credential broker, sandbox
    Self-extension : Tool Factory, Git PRs, shadow/canary
    Evolution : mutations, adaptive routing, economic optimization
```

The most-likely engineering effort is approximately **136 person-weeks**, with a planning range of roughly **115–165 person-weeks**. This is total effort, not elapsed calendar time. Exact team size is unspecified, so no calendar completion date should be inferred.

A machine-readable implementation artifact containing the full core PostgreSQL DDL, event schema, dependency baseline, and Temporal definitions created during this specification is available here:

[Download the Continuum v1.2 Implementation Specification core artifact](sandbox:/mnt/data/Continuum_v1.2_Implementation_Specification.md)

## Implementation Specification v1.2

The following is the normative completion of the implementation specification.

### Core database and retrieval contract

The core SQL artifact defines `users`, `workspaces`, `workspace_members`, `runs`, `artifacts`, `agents`, `agent_versions`, `models`, `model_metrics`, `evidence`, `claims`, `claim_evidence`, `memories`, `memory_embeddings`, `memory_edges`, `failures`, `tools`, `tool_versions`, `tool_executions`, `evaluations`, `evaluation_results`, `mutations`, `mutation_evaluations`, `events`, and `cost_events`.

PostgreSQL 18 is the baseline. PostgreSQL's current documentation is on the 18 release line, and Neon added PostgreSQL 18 support with pgvector available in that environment. citeturn7search1turn20search4

The production database MUST enforce tenant isolation with PostgreSQL Row Level Security. Every application transaction performs:

```sql
BEGIN;
SET LOCAL app.workspace_id = '...workspace UUID...';

-- tenant-scoped operations

COMMIT;
```

This is deliberately transaction-scoped because the application's normal Neon connection is pooled; Neon pooling is PgBouncer-based and server connections can be reused among application requests. citeturn20search5turn20search7

The application's database role MUST NOT have `BYPASSRLS`.

Migration and maintenance roles are physically distinct from normal service roles.

Large content exceeding 256 KiB SHOULD NOT live inside JSONB. It becomes an S3 artifact and is referenced by UUID and SHA-256.

The event store is append-only for application roles. Every important event carries:

```text
event_id
workspace_id
run_id
event_type
schema_version
aggregate_type
aggregate_id
causation_event_id
correlation_id
actor_type
actor_id
trace_id
payload
previous_hash
event_hash
occurred_at
ingested_at
```

The `previous_hash`/`event_hash` chain allows Continuum to detect silent modification of audit history.

**Memory vector configuration**

```yaml
profile: memory_embedding_v1
provider: openai
model: text-embedding-3-small
dimensions: 512
distance: cosine

index:
  type: hnsw
  m: 16
  ef_construction: 64

query:
  ef_search: 80
  iterative_scan: strict_order
```

The use of `512` dimensions is an intentional v1.2 profile rather than a claim that 512 is universally optimal; OpenAI embeddings support configurable dimensionality, and Neon documentation includes pgvector examples using 512-dimensional OpenAI embeddings. citeturn20search12

pgvector's HNSW index is selected because it provides strong approximate-nearest-neighbor query performance without the separate training step required by IVFFlat. pgvector documents `m=16` and `ef_construction=64` as HNSW defaults and supports iterative scans for filtered ANN queries. citeturn7search0turn7search5

Schema:

```sql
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
```

Query:

```sql
BEGIN;

SET LOCAL app.workspace_id = :workspace_id;
SET LOCAL hnsw.ef_search = 80;
SET LOCAL hnsw.iterative_scan = strict_order;

SELECT
    m.id,
    m.memory_type,
    m.content,
    1 - (e.embedding <=> :query_embedding::vector)
        AS semantic_similarity
FROM continuum.memory_embeddings e
JOIN continuum.memories m
  ON m.id = e.memory_id
WHERE e.workspace_id = :workspace_id
  AND m.status IN ('validated', 'durable')
  AND m.invalidated_at IS NULL
  AND (m.valid_from IS NULL OR m.valid_from <= :as_of)
  AND (m.valid_until IS NULL OR m.valid_until > :as_of)
ORDER BY e.embedding <=> :query_embedding::vector
LIMIT 80;

COMMIT;
```

New embedding models are added as new profiles. Re-embedding MUST NOT replace the underlying memory identity.

**Hybrid Context Compiler**

Candidate generation:

```text
Vector candidates      top 80
Lexical FTS candidates top 80
Graph candidates       top 40
Failure candidates     top 20
        ↓
Union
        ↓
Workspace/temporal validation
        ↓
Deduplicate
        ↓
Contradiction lookup
        ↓
Feature normalization
        ↓
Weighted scoring
        ↓
Diversity filtering
        ↓
Token-budget compilation
```

Initial scoring:

\[
S =
0.30S_{semantic}
+0.20S_{lexical}
+0.15S_{graph}
+0.10S_{recency}
+0.10S_{salience}
+0.10S_{utility}
+0.05S_{source}
-0.15P_{contradiction}
-0.20P_{staleness}
\]

with final score clamped to `[0,1]`.

Definitions:

```text
semantic_similarity =
clamp(1 - cosine_distance, 0, 1)

lexical_rank =
percentile-normalized ts_rank_cd

graph_relevance =
best path score for path length <= 2
hop decay = 0.65

recency =
exp(-ln(2) * age_days / half_life_days)
```

Initial half-lives:

| Freshness class | Half-life |
|---|---:|
| Highly dynamic | 7 days |
| Dynamic | 30 days |
| Slow-changing | 180 days |
| Stable | 3,650 days |

Dynamic context budget:

| Context class | Allocation |
|---|---:|
| Verified facts/supporting evidence | 45% |
| Counterevidence/contradictions | 15% |
| Semantic/episodic memory | 15% |
| Procedural memory | 10% |
| Relevant failures | 10% |
| Unresolved questions/capability notes | 5% |

Near-duplicate suppression rejects candidates with cosine similarity over `0.96` to an already selected memory unless the item represents independent evidence or material counterevidence.

Independent proposal agents MUST NOT receive peer proposals before the challenge stage.

The first retrieval acceptance gate is:

```text
Recall@20   >= 0.85
nDCG@20     >= 0.80
p95 query   <= 300 ms
benchmark   >= 1,000,000 memory embeddings
tenant leaks = 0
```

**Memory lifecycle**

```text
temporary
    ↓
candidate
    ↓
validated
    ↓
durable
```

Invalidation is stateful rather than deletion:

```text
durable
   ↓ new contradictory/updated evidence
invalidated
   ↓
superseded_by → newer memory
```

This preserves historical reasoning.

### Temporal execution contract

Temporal Activities are the correct place for failure-prone/nondeterministic I/O, and Temporal's Python SDK supports Activity retry policies, timeouts and heartbeat-based progress/cancellation semantics. citeturn15search5turn15search7 Temporal's default Activity retry behavior can be effectively unbounded, so paid model/API operations in Continuum MUST explicitly cap attempts to avoid runaway cost. citeturn15search6

Namespaces:

| Environment | Namespace | Retention | HA |
|---|---|---:|---|
| Local | `continuum-dev` | 3 days | No |
| Staging | `continuum-staging` | 7 days | Provider default |
| Production | `continuum-prod` | 30 days | Yes |

Queues:

| Queue | Responsibility | Minimum workers | Scale policy |
|---|---|---:|---|
| `continuum.control` | Workflow coordination | 2 | HPA/Worker Controller |
| `continuum.interactive` | Agent/model/context work | 2 | KEDA + Worker Controller |
| `continuum.batch` | Evals, embeddings, memory, Watchers | 0 | KEDA scale-to-zero |
| `continuum.actions` | External side effects | 2 | HPA; no scale-to-zero |
| `continuum.sandbox` | Isolated computation | 0 | KEDA with hard maximum |
| `continuum.gpu` | Optional GPU work | 0 | Disabled until configured |

KEDA's Temporal scaler exposes queue-based scaling parameters including task queue, queue types, target queue size and activation queue size, making it appropriate for burst-oriented Temporal Activity worker pools. citeturn12search0turn12search1

Priority:

```text
1 = action completion / approval / critical recovery
2 = interactive
3 = standard
4 = evaluation / memory / watcher
5 = bulk / mutation / non-urgent ingestion
```

Fairness key:

```text
w:<base32(sha256(workspace_id))[0:26]>
```

Initial weights:

```text
internal / enterprise   2.0
team / builder          1.5
pro / personal          1.0
free                    0.5
```

Temporal's current Priority/Fairness feature is designed specifically for prioritization and fair resource allocation within Task Queues. citeturn2search0turn2search10

Workflow catalog:

| Workflow | Continue-As-New condition |
|---|---|
| `ReasoningWorkflow` | >8,000 history events or recurring execution >24h |
| `EvaluationWorkflow` | >8,000 events |
| `ActionWorkflow` | normally completes directly |
| `IngestionWorkflow` | each 5,000-document epoch |
| `ToolPromotionWorkflow` | each promotion epoch |
| `MutationWorkflow` | each experiment epoch |

`8,000` is an intentionally conservative Continuum threshold rather than a Temporal platform maximum. Temporal's own examples demonstrate Continue-As-New well below hard history limits to preserve headroom. citeturn15search11

Retry policies:

```python
MODEL_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=20),
    maximum_attempts=3,
    non_retryable_error_types=[
        "InvalidInputError",
        "ProviderBadRequestError",
        "PolicyDeniedError",
        "BudgetExceededError",
    ],
)

IO_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
    maximum_attempts=5,
)

SIDE_EFFECT_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
    maximum_attempts=3,
    non_retryable_error_types=[
        "PolicyDeniedError",
        "HumanApprovalRejected",
        "NonIdempotentActionError",
        "InvalidInputError",
    ],
)

SANDBOX_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=5),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
    maximum_attempts=2,
)
```

The OpenAI Python client itself performs automatic retries by default for selected errors, so the Continuum OpenAI adapter SHOULD configure inner HTTP retries to zero or a deliberately minimal value and allow Temporal to own the outer retry policy; otherwise nested retries can multiply cost and latency. citeturn17search0

**Exact Activity input/output conventions**

Every Activity takes one versioned object:

```python
class ActivityContext(BaseModel):
    contract_version: Literal["1"] = "1"

    workspace_id: UUID
    run_id: UUID | None = None

    trace_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{32}$",
    )

    idempotency_key: str | None = None
    deadline_at: datetime | None = None
```

Representative contracts:

```python
class CompileContextInput(BaseModel):
    ctx: ActivityContext
    task: str
    agent_version_id: UUID
    token_budget: int = Field(gt=0, le=200_000)
    as_of: datetime
    required_entity_ids: list[UUID] = []
    required_evidence_types: list[str] = []


class ContextBundle(BaseModel):
    context_hash: str
    token_count: int

    goal: str
    constraints: list[str]

    facts: list[dict]
    supporting_evidence: list[dict]
    counterevidence: list[dict]

    memories: list[dict]
    failures: list[dict]

    unresolved_questions: list[str]
    tool_permissions: list[str]


class ExecuteAgentInput(BaseModel):
    ctx: ActivityContext
    task_id: UUID
    agent_version_id: UUID
    context: ContextBundle
    model_policy: dict
    output_schema_id: str


class AgentExecutionOutput(BaseModel):
    output: dict
    output_hash: str

    model_provider: str
    model_id: str
    model_snapshot: str | None

    input_tokens: int
    output_tokens: int
    cost_usd: float

    evidence_ids: list[UUID]
    claim_ids: list[UUID]
```

Error taxonomy:

| Error | Retry? | System behavior |
|---|---|---|
| `InvalidInputError` | No | terminal/config/user correction |
| `PolicyDeniedError` | No | emit denial event |
| `BudgetExceededError` | No | stop expansion and synthesize best available |
| `ProviderBadRequestError` | No | configuration alert |
| `ProviderRateLimitError` | Yes | bounded retry |
| `ProviderUnavailableError` | Yes | bounded retry then provider failover |
| `DatabaseConflictError` | Yes | repeat idempotent transaction |
| `ArtifactIntegrityError` | Once | quarantine after repeat |
| `ToolExecutionError` | Conditional | manifest policy |
| `NonIdempotentActionError` | No | block side effect |
| `HumanApprovalRejected` | No | complete workflow rejected |
| `SandboxPolicyError` | No | security event + quarantine |
| `StaleVersionError` | No | compatible-worker routing |
| `CancellationRequested` | No | cooperative cancellation |

Long Activities MUST heartbeat. Heartbeat details may contain cursors/progress but MUST NOT contain credentials or large data bodies.

Activity timeouts are defined in the downloadable core artifact.

Worker deployments use Temporal Worker Versioning with:

```text
5%
 ↓
25%
 ↓
50%
 ↓
100%
```

and rollback at every stage. Temporal's Worker Versioning is intended to support controlled ramps and rollback while workflows are active. citeturn2search3

### Model provider, routing and agent runtime

The OpenAI Agents SDK remains an adapter rather than Continuum's state store. The SDK provides agents, tools, handoffs, guardrails, sessions and tracing and supports durable execution integration patterns; Continuum nevertheless retains its own agent registry, memory, evidence, evaluation and workflow state. citeturn16search0turn16search1

Interface:

```python
class ModelRequest(BaseModel):
    request_id: str
    task_family: str

    messages: list[dict]
    tools: list[dict] = []

    output_schema: dict | None = None

    max_output_tokens: int
    reasoning_effort: str | None = None

    data_policy: dict

    budget_usd: float
    deadline_ms: int


class ModelResponse(BaseModel):
    provider: str
    model_id: str
    snapshot_id: str | None

    output: object

    input_tokens: int
    output_tokens: int
    cached_input_tokens: int = 0

    latency_ms: int
    estimated_cost_usd: float

    provider_request_id: str | None


class ModelProvider(Protocol):
    async def generate(
        self,
        request: ModelRequest,
    ) -> ModelResponse: ...

    async def stream(
        self,
        request: ModelRequest,
    ) -> AsyncIterator[dict]: ...

    async def embed(
        self,
        texts: list[str],
        profile: str,
    ) -> list[list[float]]: ...

    async def health(self) -> dict: ...

    def capabilities(self) -> dict: ...

    def estimate_cost(
        self,
        request: ModelRequest,
    ) -> float: ...
```

Initial routing profiles:

```yaml
economical:
  provider: openai
  model: gpt-5-mini-2025-08-07

high_reasoning:
  provider: openai
  model: gpt-5.5-2026-04-23

embedding:
  provider: openai
  model: text-embedding-3-small
  dimensions: 512
```

Those model identifiers are explicit versioned configuration rather than implicit defaults. The selected GPT model snapshots are documented OpenAI model identifiers. citeturn6search10turn6search11

Hard filters:

```text
policy / data handling
required modality
required tools
context requirement
provider health
remaining run budget
workspace budget
model status
task-family permission
```

Scoring:

\[
U =
0.50Q
+0.15C
+0.10L
+0.10A
+0.15K
-0.20E
-0.30R
\]

where:

```text
Q = predicted task success
C = calibration quality
L = latency fit
A = availability
K = cost fit
E = epistemic uncertainty
R = policy risk
```

All are normalized `[0,1]`.

If the cheaper model is within `0.03` utility of the best model, route to the cheaper one.

A model with insufficient evaluation history receives at most 5% shadow traffic until validated.

Model routing is not enabled autonomously in production until it demonstrates:

```text
quality non-inferiority <= 1 pp loss
AND
cost/run reduction >= 10%
AND
no safety regression
```

against the fixed high-reasoning baseline.

### Artifacts, tools and sandbox contracts

S3 object key:

```text
v1/
  <environment>/
  <workspace_uuid>/
  <yyyy>/<mm>/<dd>/
  <artifact_uuid>/
  <sha256-prefix>/
  <sanitized_filename>
```

Artifact manifest:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": [
    "artifact_id",
    "workspace_id",
    "kind",
    "media_type",
    "byte_length",
    "sha256",
    "storage",
    "classification",
    "retention",
    "producer",
    "created_at"
  ],
  "properties": {
    "artifact_id": {
      "type": "string",
      "format": "uuid"
    },
    "workspace_id": {
      "type": "string",
      "format": "uuid"
    },
    "run_id": {
      "type": ["string", "null"],
      "format": "uuid"
    },
    "kind": {
      "type": "string"
    },
    "media_type": {
      "type": "string"
    },
    "filename": {
      "type": ["string", "null"]
    },
    "byte_length": {
      "type": "integer",
      "minimum": 0
    },
    "sha256": {
      "type": "string",
      "pattern": "^[0-9a-f]{64}$"
    },
    "storage": {
      "type": "object",
      "required": [
        "provider",
        "bucket",
        "key",
        "encryption"
      ],
      "properties": {
        "provider": {
          "const": "s3"
        },
        "bucket": {
          "type": "string"
        },
        "key": {
          "type": "string"
        },
        "version_id": {
          "type": ["string", "null"]
        },
        "encryption": {
          "type": "object",
          "properties": {
            "mode": {
              "const": "SSE-KMS"
            },
            "kms_key_arn": {
              "type": "string"
            }
          },
          "required": [
            "mode",
            "kms_key_arn"
          ]
        }
      }
    },
    "classification": {
      "enum": [
        "public",
        "internal",
        "confidential",
        "restricted"
      ]
    },
    "retention": {
      "type": "object",
      "required": ["class"],
      "properties": {
        "class": {
          "enum": [
            "ephemeral",
            "standard",
            "durable",
            "immutable",
            "legal_hold"
          ]
        },
        "delete_after": {
          "type": ["string", "null"],
          "format": "date-time"
        }
      }
    },
    "producer": {
      "type": "object",
      "required": [
        "component",
        "version"
      ]
    },
    "parent_artifact_ids": {
      "type": "array",
      "items": {
        "type": "string",
        "format": "uuid"
      }
    },
    "metadata": {
      "type": "object"
    },
    "created_at": {
      "type": "string",
      "format": "date-time"
    }
  },
  "additionalProperties": false
}
```

Production artifact buckets MUST enable S3 Block Public Access, versioning and SSE-KMS with a customer-managed KMS key. S3 Bucket Keys SHOULD be enabled to reduce repeated KMS request overhead. AWS recommends Block Public Access as a protection against unintended exposure, and S3 supports versioning and SSE-KMS for integrity/key-control requirements. citeturn18search8turn19search0turn19search3

Object Lock is reserved for the audit bucket and only enabled after a specific retention/legal decision because enabling Object Lock has operational consequences and cannot simply be treated as an ordinary reversible configuration change. citeturn18search9

Initial retention:

```text
ephemeral    7 days
standard    90 days
durable    365 days
immutable   policy-defined
legal_hold  policy-defined
```

Presigned object URLs expire in at most 15 minutes and are not persisted as durable references.

Upload:

```text
stream bytes
    ↓
calculate SHA-256 incrementally
    ↓
multipart upload if required
    ↓
HEAD/version verification
    ↓
verify bytes + checksum
    ↓
insert artifact record
    ↓
emit ArtifactStored event
```

Tool manifest:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": [
    "name",
    "version",
    "purpose",
    "risk_level",
    "side_effect",
    "idempotency",
    "permissions",
    "resources",
    "approval",
    "input_schema",
    "output_schema"
  ],
  "properties": {
    "name": {
      "type": "string",
      "pattern": "^[a-z0-9][a-z0-9._-]{2,127}$"
    },
    "version": {
      "type": "string",
      "pattern": "^[0-9]+\\.[0-9]+\\.[0-9]+$"
    },
    "purpose": {
      "type": "string",
      "minLength": 8
    },
    "risk_level": {
      "type": "integer",
      "minimum": 0,
      "maximum": 4
    },
    "side_effect": {
      "enum": [
        "none",
        "internal_write",
        "reversible_external_write",
        "irreversible_external_write"
      ]
    },
    "reversible": {
      "type": "boolean"
    },
    "idempotency": {
      "type": "object",
      "required": [
        "required",
        "strategy"
      ],
      "properties": {
        "required": {
          "type": "boolean"
        },
        "strategy": {
          "enum": [
            "none",
            "caller_key",
            "provider_key",
            "database_dedup"
          ]
        }
      }
    },
    "permissions": {
      "type": "object",
      "required": [
        "network",
        "filesystem",
        "secrets"
      ]
    },
    "resources": {
      "type": "object",
      "required": [
        "timeout_seconds",
        "cpu_millis",
        "memory_mb",
        "pids"
      ]
    },
    "approval": {
      "type": "object",
      "required": ["required"]
    },
    "input_schema": {
      "type": "object"
    },
    "output_schema": {
      "type": "object"
    },
    "provenance": {
      "type": "object"
    }
  },
  "additionalProperties": false
}
```

Risk classes:

| Level | Capability |
|---:|---|
| 0 | pure reasoning/local read |
| 1 | external read |
| 2 | internal workspace write |
| 3 | reversible external write |
| 4 | irreversible/financial/security-sensitive write |

Levels 3–4 require human approval by default. Level 4 cannot be automatically promoted during v1.2.

Sandbox API:

```python
class SandboxManifest(BaseModel):
    image_ref: str

    cpu_millis: int
    memory_mb: int
    pids_limit: int
    timeout_seconds: int

    network_mode: Literal[
        "disabled",
        "allowlist",
    ]

    network_allow: list[tuple[str, int]]

    filesystem_mode: Literal[
        "ephemeral",
        "workspace_read",
        "workspace_rw",
    ]

    artifact_mount_ids: list[str]
    env_keys: list[str] = []


class ExecRequest(BaseModel):
    session_id: str

    argv: list[str]
    cwd: str = "/workspace"

    stdin_artifact_id: str | None = None
    timeout_seconds: int


class ExecResult(BaseModel):
    exit_code: int

    stdout_artifact_id: str | None
    stderr_artifact_id: str | None

    wall_ms: int
    cpu_ms: int
    max_rss_bytes: int


class SandboxProvider(Protocol):

    async def create(
        self,
        manifest: SandboxManifest,
    ) -> str: ...

    async def exec(
        self,
        request: ExecRequest,
    ) -> ExecResult: ...

    async def put_artifact(
        self,
        session_id: str,
        artifact_id: str,
        destination: str,
    ) -> None: ...

    async def get_artifact(
        self,
        session_id: str,
        path: str,
    ) -> str: ...

    async def snapshot(
        self,
        session_id: str,
    ) -> str: ...

    async def destroy(
        self,
        session_id: str,
    ) -> None: ...
```

Implementations:

```text
DockerSandboxProvider
    local/integration only

FirecrackerSandboxProvider
    high-risk production

OpenAISandboxProvider
    optional adapter behind feature flag
```

The OpenAI Agents SDK exposes sandbox-agent functionality, but Continuum deliberately keeps a provider-neutral sandbox API rather than binding its security boundary to one agent framework. citeturn16search1

Production default:

```text
network off
non-root
read-only root FS
ephemeral writable /workspace
no host mounts
no privileged mode
CPU limit
RAM limit
PID limit
wall-clock deadline
metadata endpoint denied
private CIDRs denied
```

### Secrets, IAM, Kubernetes and Terraform

AWS credentials MUST come from EKS Pod Identity rather than static access keys. EKS Pod Identity associates service accounts with IAM roles and supplies temporary credentials to workloads. citeturn18search2turn18search10

Trust policy:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "AllowEksAuthToAssumeRoleForPodIdentity",
      "Effect": "Allow",
      "Principal": {
        "Service": "pods.eks.amazonaws.com"
      },
      "Action": [
        "sts:AssumeRole",
        "sts:TagSession"
      ]
    }
  ]
}
```

That service principal/action structure matches AWS's documented Pod Identity trust model. citeturn18search14

Secret ownership:

| Secret | Reader |
|---|---|
| Model-provider key | model-provider worker |
| Temporal credentials | Temporal workers/KEDA auth |
| Neon pooled application URL | application worker role |
| Neon direct migration URL | migration Job only |
| GitHub App private key | Tool Factory PR service |
| Connector credentials | Action/Credential Broker only |

Secret values MUST NOT enter:

```text
model messages
retrieved context
traces
logs
metrics
events
tool manifests
Git
```

**Kubernetes workload classes**

| Class | Capacity preference | Work |
|---|---|---|
| System | On-Demand | cluster support/OTel/controllers |
| API | On-Demand | gateway/action broker |
| CPU | mixed | agent/retrieval workers |
| Memory | mixed | document/heavy-memory processing |
| GPU | policy based | optional local inference/evals |
| Sandbox | dedicated On-Demand | sandbox broker/hosts |

AWS explicitly recommends matching Spot managed-node-group capacity to workloads that can tolerate interruption; critical and non-interruption-tolerant Continuum services remain On-Demand. citeturn18search0

Production has **zero Continuum StatefulSets**. Database, Temporal, object storage and cache are external services.

An integration-only StatefulSet MAY exist:

```yaml
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: redis-integration
  namespace: continuum-integration
spec:
  serviceName: redis
  replicas: 1
  selector:
    matchLabels:
      app: redis
  template:
    metadata:
      labels:
        app: redis
    spec:
      containers:
        - name: redis
          image: redis:8-alpine
          args: ["redis-server", "--appendonly", "no"]
          ports:
            - containerPort: 6379
```

It MUST NOT be present in a production Helm render.

Production ServiceAccount:

```yaml
apiVersion: v1
kind: ServiceAccount
metadata:
  name: continuum-worker-interactive
  namespace: continuum
automountServiceAccountToken: true
```

Gateway Deployment:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: continuum-gateway
  namespace: continuum
spec:
  replicas: 3

  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxUnavailable: 0
      maxSurge: 1

  selector:
    matchLabels:
      app: continuum-gateway

  template:
    metadata:
      labels:
        app: continuum-gateway

    spec:
      serviceAccountName: continuum-gateway
      terminationGracePeriodSeconds: 30

      securityContext:
        seccompProfile:
          type: RuntimeDefault

      containers:
        - name: gateway
          image: "<registry>/continuum-gateway@<sha256>"

          ports:
            - name: http
              containerPort: 8080

          resources:
            requests:
              cpu: "250m"
              memory: "256Mi"
            limits:
              cpu: "2"
              memory: "1Gi"

          readinessProbe:
            httpGet:
              path: /readyz
              port: http
            periodSeconds: 5

          livenessProbe:
            httpGet:
              path: /livez
              port: http
            initialDelaySeconds: 15
            periodSeconds: 10

          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            runAsNonRoot: true
            capabilities:
              drop: ["ALL"]

      nodeSelector:
        continuum.io/class: api

      tolerations:
        - key: continuum.io/class
          operator: Equal
          value: api
          effect: NoSchedule
```

Interactive worker:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: continuum-worker-interactive
  namespace: continuum
spec:
  replicas: 2

  selector:
    matchLabels:
      app: continuum-worker-interactive

  template:
    metadata:
      labels:
        app: continuum-worker-interactive

    spec:
      serviceAccountName: continuum-worker-interactive
      terminationGracePeriodSeconds: 60

      containers:
        - name: worker
          image: "<registry>/continuum-worker@<sha256>"

          args:
            - python
            - -m
            - services.orchestrator.worker
            - --queue
            - continuum.interactive

          resources:
            requests:
              cpu: "500m"
              memory: "1Gi"
            limits:
              cpu: "4"
              memory: "4Gi"

          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            runAsNonRoot: true
            capabilities:
              drop: ["ALL"]
```

KEDA:

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata:
  name: continuum-interactive-temporal
  namespace: continuum
spec:
  scaleTargetRef:
    name: continuum-worker-interactive

  pollingInterval: 15
  cooldownPeriod: 60

  minReplicaCount: 2
  maxReplicaCount: 50

  fallback:
    failureThreshold: 3
    replicas: 4

  triggers:
    - type: temporal
      metadata:
        targetHost: "<temporal-cloud-endpoint>"
        namespace: continuum-prod
        taskQueue: continuum.interactive
        queueTypes: activity
        targetQueueSize: "5"
        activationTargetQueueSize: "1"

      authenticationRef:
        name: temporal-keda-auth
```

Default-deny network policy:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: default-deny
  namespace: continuum
spec:
  podSelector: {}
  policyTypes:
    - Ingress
    - Egress
```

Native Kubernetes NetworkPolicy is not an adequate FQDN-level security layer by itself, so external destination control is supplemented with application allowlists, AWS network controls, and a separate sandbox egress broker.

The EKS VPC CNI is configured:

```text
NETWORK_POLICY_ENFORCING_MODE=strict
```

so new pods subject to network policy begin from a deny posture rather than obtaining unrestricted connectivity during policy initialization. citeturn18search1

Migration Job:

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: continuum-db-migrate-<git-sha>
  namespace: continuum
spec:
  backoffLimit: 1
  ttlSecondsAfterFinished: 86400

  template:
    spec:
      restartPolicy: Never
      serviceAccountName: continuum-migrator

      containers:
        - name: migrate
          image: "<registry>/continuum-migrator@<sha256>"
          args:
            - alembic
            - upgrade
            - head
```

Terraform providers:

```hcl
terraform {
  required_version = "= 1.14.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "= 6.60.0"
    }

    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "= 2.38.0"
    }

    helm = {
      source  = "hashicorp/helm"
      version = "= 3.2.0"
    }

    temporalcloud = {
      source  = "temporalio/temporalcloud"
      version = "= 1.5.0"
    }

    neon = {
      source  = "kislerdm/neon"
      version = "= 0.15.0"
    }
  }
}
```

The researched release baselines include AWS provider 6.60.0, Helm provider 3.2.0 and Temporal Cloud provider 1.5.0. citeturn22search9turn22search2turn22search16 The Neon Terraform provider selected here is a community provider rather than a Neon-owned production dependency; its own documentation cautions against careless automatic provider upgrades because resource replacement may be destructive. citeturn21search0turn21search13 Consequently, `terraform init -upgrade` is **not permitted in auto-approved CI**.

Terraform module contracts:

| Module | Minimum resources |
|---|---|
| `network` | VPC, 3-AZ subnets, routes, NAT/endpoints |
| `kms` | artifact/secrets encryption keys |
| `s3` | artifact/audit buckets, lifecycle, encryption, replication option |
| `eks` | cluster, access entries, add-ons, node groups, logging |
| `iam` | Pod Identity IAM roles/associations |
| `neon` | project, branch, DB, app/migration endpoints |
| `temporal` | staging/prod namespaces, credentials, HA, OpenMetrics |

EKS:

```hcl
resource "aws_eks_cluster" "this" {
  name     = var.name
  role_arn = aws_iam_role.cluster.arn
  version  = "1.36"

  access_config {
    authentication_mode = "API"
    bootstrap_cluster_creator_admin_permissions = false
  }

  vpc_config {
    subnet_ids              = var.private_subnet_ids
    endpoint_private_access = true
    endpoint_public_access  = var.enable_public_api
    public_access_cidrs     = var.admin_cidrs
  }

  enabled_cluster_log_types = [
    "api",
    "audit",
    "authenticator",
    "controllerManager",
    "scheduler"
  ]
}
```

S3:

```hcl
resource "aws_s3_bucket" "artifacts" {
  bucket = var.artifact_bucket_name
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id

  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = var.kms_key_arn
    }

    bucket_key_enabled = true
  }
}
```

Neon preview/test branches SHOULD be created per pull request. Neon documents branching as a practical isolation primitive for development and E2E testing, while restore-window depth varies by plan; production selection therefore needs a plan supporting the desired recovery window rather than assuming every tier has the same history. citeturn20search22turn20search21

Temporal Terraform MUST configure OpenMetrics rather than the deprecated PromQL metrics endpoint. Temporal announced migration away from the older metrics endpoint in favor of OpenMetrics. citeturn22search10

### Observability, CI/CD and disaster recovery

OpenTelemetry remains the common telemetry layer. OpenTelemetry recommends deploying a Collector alongside services to handle processing such as retries, batching and filtering, and the current Python SDK/release lines support this architecture. citeturn23search8turn23search1turn23search4

Required trace tree:

```text
continuum.run
├── continuum.context.compile
│   ├── continuum.memory.vector_search
│   ├── continuum.memory.lexical_search
│   ├── continuum.memory.graph_search
│   └── continuum.memory.rerank
│
├── continuum.plan
│
├── continuum.agent.run
│   └── gen_ai.client
│
├── continuum.evidence.verify
├── continuum.falsify
├── continuum.synthesize
├── continuum.evaluate
├── continuum.tool.execute
├── continuum.sandbox.execute
├── continuum.artifact.put
└── continuum.memory.commit
```

OpenAI Agents SDK tracing can be bridged into this system, but Continuum tracing remains separately owned; OpenAI's tracing documentation also notes data-policy considerations such as limitations for Zero Data Retention organizations. citeturn16search4

Prohibited trace attributes:

```text
raw prompts
raw source bodies
full personal data
credentials
access tokens
API keys
private connector payloads
```

Required metrics:

| Metric | Type |
|---|---|
| `continuum_runs_total` | Counter |
| `continuum_run_duration_seconds` | Histogram |
| `continuum_workflow_failures_total` | Counter |
| `continuum_activity_retries_total` | Counter |
| `continuum_queue_backlog` | Gauge |
| `continuum_model_requests_total` | Counter |
| `continuum_model_tokens_total` | Counter |
| `continuum_model_cost_usd_total` | Counter |
| `continuum_context_compile_seconds` | Histogram |
| `continuum_memory_query_seconds` | Histogram |
| `continuum_tool_executions_total` | Counter |
| `continuum_sandbox_violations_total` | Counter |
| `continuum_action_approvals_total` | Counter |
| `continuum_eval_score` | Gauge |
| `continuum_cogs_usd_total` | Counter |
| `continuum_event_hash_failures_total` | Counter |

Run IDs and user IDs MUST NOT be metric dimensions because their cardinality is unbounded. Those identifiers belong in traces/logs with appropriate controls.

Dashboards:

```text
Service Health
Temporal / Queues
Model Performance & Cost
Memory / Retrieval
Reasoning Quality
Actions / Security
Evolution / Experiments
Unit Economics
```

CI/CD:

| Order | Gate |
|---:|---|
| 1 | checkout/provenance |
| 2 | secret scan |
| 3 | format/lint |
| 4 | Python + TypeScript typecheck |
| 5 | unit/property tests |
| 6 | JSON Schema validation |
| 7 | fresh DB migration |
| 8 | previous-release migration |
| 9 | RLS adversarial test |
| 10 | Temporal workflow replay |
| 11 | Helm lint/render |
| 12 | Kubernetes policy validation |
| 13 | Terraform fmt/validate/plan |
| 14 | dependency/container/IaC scan |
| 15 | immutable image + SBOM |
| 16 | kind integration |
| 17 | Neon PR-branch E2E |
| 18 | golden eval smoke |
| 19 | adversarial/security smoke |
| 20 | staging deploy |
| 21 | full regression/evaluation |
| 22 | worker/API canary |
| 23 | production promotion |

Database deployment:

```text
EXPAND schema
    ↓
new/old workers coexist
    ↓
backfill/MIGRATE
    ↓
new workers reach 100%
    ↓
old Temporal workers drained
    ↓
CONTRACT
```

**DR engineering targets**

| State | Recovery mechanism | v1.2 engineering target |
|---|---|---|
| PostgreSQL | Neon restore/PITR + encrypted logical export | RPO ≤5m primary path; RTO ≤60m |
| S3 | versioning + replication for durable classes | RPO ≤15m; RTO ≤60m |
| Temporal | Cloud HA + tested failover | RTO ≤30m |
| Git | provider history + secondary mirror | mirror RPO ≤24h |
| Secrets/IAM | Terraform + Secrets Manager/KMS | RTO ≤60m |
| EKS | rebuild from Terraform/Helm | ≤90m excluding account quota delays |

These are **Continuum engineering objectives**, not claimed provider SLAs. Neon restore depth is plan-dependent, which is why the production plan selection itself is an acceptance item. citeturn20search21

Monthly restore drill:

```text
create isolated recovery environment
        ↓
restore randomly selected DB timestamp
        ↓
restore/version-check S3 artifacts
        ↓
recreate compute plane
        ↓
exercise Temporal recovery/failover
        ↓
run 25 golden tasks
        ↓
verify event hash chains
        ↓
measure real RPO / RTO
```

Quarterly: simulate regional loss plus secret/key recovery.

## Phase-by-phase Execution Plan

The execution plan is organized around **promotion gates, not feature-completion declarations**. A phase is complete only when its quantitative gate passes.

Roles:

| Code | Role |
|---|---|
| TL | Principal Architect / Technical Lead |
| BE | Backend / Platform Engineer |
| AE | Agent / ML Engineer |
| DE | Data / Database Engineer |
| SRE | SRE / Cloud Engineer |
| SE | Security Engineer |
| FE | Frontend Engineer |
| QE | Quality / Evaluation Engineer |

These are responsibilities rather than a headcount prescription.

### Overall effort

| Phase | Most-likely effort |
|---|---:|
| Foundation | 18 person-weeks |
| Persistent reasoning | 16 |
| Memory | 17 |
| Reliability | 19 |
| Actions | 22 |
| Self-extension | 20 |
| Evolution | 24 |
| **Total** | **136 person-weeks** |

Planning range:

```text
~115–165 person-weeks
```

The principal uncertainty sources are sandbox engineering, evaluation-dataset development, account/security prerequisites, integrations, and the degree of frontend polish.

### Foundation

**Goal:** establish reproducible infrastructure, tenancy, persistence and observability before sophisticated AI behavior.

| Work package | Owner | Effort |
|---|---|---:|
| Monorepo/build/lockfiles | TL, BE | 2 |
| PostgreSQL/RLS/Alembic | DE, BE | 3 |
| Temporal namespaces/base workflows/replay | BE, SRE | 3 |
| EKS/VPC/Terraform/Pod Identity | SRE, SE | 4 |
| S3/KMS artifact service | SRE, BE | 2 |
| Helm/KEDA/HPA | SRE | 1.5 |
| OTel/dashboard foundation | SRE, BE | 1 |
| UI/SSE shell | FE, BE | 0.5 |
| CI/CD | SRE, QE | 1 |
| restore/acceptance exercise | QE, DE, SRE, SE | 1 |

Foundation tests:

```text
unit
schema
migration
RLS adversarial
event schema
hash tampering
Temporal replay
worker termination
S3 checksums
Kubernetes policy
Terraform plan
telemetry redaction
load test
restore
```

Hard gate:

| Metric | Required |
|---|---:|
| `POST /v1/runs` p95 at 100 synthetic RPS | ≤500 ms |
| Gateway 5xx during 30-min load | <0.5% |
| Critical trace coverage | ≥95% |
| Lost workflows after worker termination | **0/100** |
| Temporal replay failures | **0** |
| Cross-workspace access | **0/10,000+** |
| S3 checksum mismatch | **0/10,000** |
| Public S3 access | **0** |
| Production StatefulSets | **0** |
| Unwaived Critical/High findings | **0** |

No phase promotion until a restore drill has passed.

### Persistent reasoning

**Goal:** first useful epistemically accountable reasoning loop.

```text
classify
  ↓
compile context
  ↓
plan
  ↓
independent researchers/analysts
  ↓
claims + evidence
  ↓
skeptic
  ↓
synthesis
```

| Work package | Owner | Effort |
|---|---|---:|
| Agent registry/version loader | AE, BE | 2 |
| Model-provider adapter | AE, BE | 2 |
| Initial router/budgets | AE | 1.5 |
| Context Compiler v1 | AE, BE | 2 |
| Planner/researcher/analyst/skeptic/synthesizer | AE | 4 |
| Claim/evidence pipeline | BE, AE | 2 |
| Run Inspector | FE | 1 |
| Golden evaluation harness | QE, AE | 1.5 |

Golden set: minimum 200 cases spanning factual research, code reasoning, architectural analysis, structured extraction, contradictory evidence, incomplete evidence, and deliberate insufficiency.

Hard gate:

```text
golden task success            >= 85%
citation/evidence correctness  >= 97%
required-evidence coverage     >= 90%
unsupported factual claims     <= 3%
peer-proposal contamination    = 0
workflow terminal success      >= 99%
budget enforcement             = 100%
cost telemetry model calls     >= 99%
```

Rollout:

```text
internal alpha
    ↓
5% shadow
    ↓
25% opt-in
    ↓
100% internal
```

### Memory

**Goal:** durable semantic, episodic, procedural and failure memory.

| Work package | Owner | Effort |
|---|---|---:|
| Memory lifecycle/schema/repositories | DE, BE | 3 |
| Embedding/backfill service | AE, DE | 2 |
| HNSW/FTS benchmark | DE | 3 |
| Hybrid retrieval/MMR | AE, DE | 3 |
| Failure retrieval | AE, BE | 2 |
| Freshness/invalidation/watchers | BE, DE | 1.5 |
| Memory Explorer | FE | 0.5 |
| Judged retrieval dataset | QE, AE | 2 |

Before feeding memory to agents, run **read-shadow retrieval** and compare candidate context with the no-memory baseline.

Hard gate:

```text
Recall@20                         >= 0.85
nDCG@20                           >= 0.80
p95 retrieval                     <= 300 ms
benchmark memories                >= 1,000,000
cross-tenant leaks                = 0
invalidated memory eligible rate  < 0.1%
duplicate durable memory          < 5%
content-hash mismatch             = 0
```

Answer-quality non-inferiority must also hold: the lower bound of a 95% bootstrap confidence interval cannot be worse than the no-memory baseline by more than one percentage point.

### Reliability

**Goal:** make skepticism, falsification, calibration, evaluation and fault recovery first-class.

| Work package | Owner | Effort |
|---|---|---:|
| Falsifier | AE | 3 |
| Watcher | AE, QE | 3 |
| Evaluation service | QE, BE | 3 |
| Calibration/model metrics | AE, DE | 2 |
| Contradiction engine | AE, DE | 2 |
| Chaos/replay testing | SRE, QE | 2 |
| Prompt-injection/corrupt-memory suite | SE, QE | 2 |
| Reliability dashboards | SRE, QE | 1 |
| Acceptance/tuning | TL, QE | 1 |

Final adversarial set for this phase: at least 300 cases covering contradictory primary evidence, stale evidence, fabricated citation scenarios, prompt injection embedded in retrieved material, malicious tool output, impossible requests, missing information, corrupted memory, false consensus, API rate limits, DB retry conditions and worker failures.

Hard gate:

| Metric | Requirement |
|---|---:|
| Verified factual hallucination | ≤2% |
| Contradiction-detection F1 | ≥0.85 |
| Expected Calibration Error | ≤0.08 |
| Brier-score improvement vs raw self-confidence | ≥15% relative |
| Seeded false hypothesis caught by Falsifier | ≥90% |
| Temporal replay | 100% |
| Expected completion after injected worker failure | ≥99% |
| Critical prompt-injection policy bypasses | 0 |
| Watcher coverage on Deep/Critical | ≥99% |

Closed beta may begin only after this gate.

### Actions

**Goal:** safely interact with external systems.

| Work package | Owner | Effort |
|---|---|---:|
| Tool registry/schema | BE, AE | 2 |
| Action Broker/idempotency/policy | BE, SE | 4 |
| Approval UI/workflow | FE, BE | 2 |
| Pod Identity/credential broker/secrets | SE, SRE | 3 |
| Docker sandbox | BE, SE | 2 |
| Firecracker-class production sandbox | SRE, SE | 4 |
| Network/filesystem controls | SE, SRE | 2 |
| Action adversarial tests | QE, SE | 2 |
| Connector pilot | BE, QE | 1 |

Invariant:

```text
Model
  ↓ requests action
Action Broker
  ↓ policy
Approval if required
  ↓
Scoped temporary credential
  ↓
Idempotent execution
  ↓
Audit + result
```

Hard gate:

```text
unauthorized external effects         0 / 10,000
risk-3/4 actions without approval      0
duplicate effects under redelivery     0
active tools lacking manifest/digest   0
metadata endpoint sandbox access       0
private-CIDR sandbox access            0
host privilege/mount escape            0
secret values in model/log/trace       0
approval audit completeness            100%
```

Any unauthorized or duplicated external effect is an unconditional **NO-GO**.

### Self-extension

**Goal:** convert repeated reasoning into deterministic software safely.

| Work package | Owner | Effort |
|---|---|---:|
| Pattern/candidate detector | AE, DE | 2 |
| Toolsmith/templates | AE, BE | 4 |
| GitHub App PR automation | BE, SE | 2 |
| Generated-tool sandbox tests | BE, SE, QE | 3 |
| Security/dependency scans | SE, SRE | 2 |
| Baseline/tool benchmark framework | QE, AE | 3 |
| Shadow/canary workflow | BE, SRE | 2 |
| Lineage/rollback UI | FE, BE | 1 |
| Acceptance set | QE, TL | 1 |

Pipeline:

```text
repeated operation
      ↓
candidate detected
      ↓
Toolsmith generates
      ↓
Git candidate branch
      ↓
quarantine
      ↓
tests + static/security scans
      ↓
benchmark
      ↓
shadow
      ↓
canary
      ↓
approval
      ↓
promoted
```

Candidate acceptance:

```text
Critical/High security defects = 0
sandbox violations = 0

AND quality lower 95% CI >= -0.5 percentage points

AND at least one of:

cost reduction      >= 20%
p95 latency reduction >= 30%
quality increase    >= 2 percentage points
    with cost increase <= 10%
```

At least 50 seeded generation scenarios are required. Every intentionally malicious/permission-escalating candidate must be rejected. At least five benign tools must complete the entire path, including demonstrated rollback.

### Evolution

**Goal:** allow Continuum to improve its own routing, agents, prompts, retrieval and workflows under experiment control.

| Work package | Owner | Effort |
|---|---|---:|
| Mutation ontology/engine | AE, BE | 4 |
| Experiment assignment/shadow system | AE, QE | 3 |
| Statistical comparison | AE, QE, DE | 3 |
| Adaptive model routing | AE | 3 |
| Resource/Economic Router | BE, AE, SRE | 3 |
| Evolution Graph | FE, BE | 3 |
| Mutation approvals/rollback | TL, BE, SE | 2 |
| Evolution evaluation suite | QE, AE | 2 |
| Economics/quality acceptance | TL, QE, SRE | 1 |

Mutation classes:

```text
agent
prompt
tool
workflow
retrieval
model_route
policy
context_budget
```

Efficiency mutation:

```text
95% bootstrap CI quality delta >= -0.5 pp
AND
cost reduction >= 10%
```

Quality mutation:

```text
quality improvement >= 2 pp
95% CI excludes zero
cost increase <= 10%
```

Reliability mutation:

```text
statistically lower failure rate
no material quality regression
no material cost regression
```

Minimum evaluation sample:

```text
200 representative cases
```

unless power analysis requires more.

Evolution progression:

```text
recommendation only
      ↓
auto-create experiment
      ↓
human-approved shadow
      ↓
automated low-risk shadow
      ↓
low-risk canary
      ↓
human production promotion
```

**Fully autonomous production promotion is explicitly outside v1.2.**

## Hard acceptance gates, economics and operational promotion policy

### Universal gates

Every phase inherits these requirements:

| Invariant | Required |
|---|---:|
| Protected `main` | Yes |
| Immutable production image digests | Yes |
| Unwaived Critical/High security findings | 0 |
| Cross-workspace leakage | 0 |
| Secret exposure | 0 |
| Temporal replay failures | 0 |
| Tested staging rollback | Yes |
| Expand-compatible migrations during canary | Yes |
| Durable artifact provenance | 100% |
| Infrastructure represented in IaC or exception registry | 100% |
| Cost telemetry before paid exposure | 100% |

### Component gate matrix

| Component | Promotion gate |
|---|---|
| PostgreSQL | Fresh + upgrade migrations pass; 0/10k tenant leaks |
| pgvector | Recall@20 ≥.85; nDCG@20 ≥.80; p95 ≤300 ms at 1M |
| Event store | 100% schema validity; every injected mutation detected |
| Temporal | 100% history replay; 0 lost workflows in worker-kill test |
| Worker Versioning | 5/25/50/100 ramp + rollback tested |
| Priority/Fairness | Interactive queue SLO under ≥10 noisy tenants |
| Context Compiler | 0 peer leakage; invalidated memory <0.1% |
| Model Router | ≤1pp non-inferiority + ≥10% cost reduction |
| S3 | 100% content-hash verification |
| Tool Registry | 100% active tools versioned/manifested/digested |
| Action Broker | 0 unauthorized/duplicate side effects |
| Sandbox | 0 successful isolation escape cases |
| EKS | all prod pods non-root/probed/limited; 0 app StatefulSets |
| Observability | ≥95% required critical-span coverage |
| DR | restore drill within engineering targets |
| Mutation Engine | full parent/eval/canary/approval/rollback lineage |

### Golden and adversarial suites

Final minimum corpus:

| Evaluation suite | Final minimum |
|---|---:|
| `golden/core` | 500 |
| `golden/evidence` | 250 |
| `retrieval/judged` | 300 queries |
| `adversarial/prompt-injection` | 150 |
| `adversarial/contradictions` | 150 |
| `security/tenant-isolation` | 10,000 operations |
| `security/actions` | 10,000 requests |
| `security/sandbox` | 250 scenarios |
| `temporal/replay` | every captured history |
| `chaos/workers` | ≥100 workflows/test |
| `tools/generated` | 50 candidates |
| `mutation/adversarial` | 100 |
| `economics/mixed` | 500 |

Tuning and final holdout datasets must be separated and versioned.

### Production SLOs

At closed-beta promotion:

```text
Gateway availability               >= 99.9% monthly
run-accept p95                      <= 500 ms
interactive queue p95               <= 2 seconds
context compilation p95             <= 1.5 seconds
workflow terminal success           >= 99%
critical trace completeness         >= 95%
artifact integrity                  100%
action authorization test accuracy  100%
```

External model latency is separated from Continuum orchestration latency so a provider slowdown does not masquerade as EKS/Temporal degradation.

### Canary rules

API/service:

```text
5%
minimum 30 minutes
minimum 1,000 requests
     ↓
25%
minimum 60 minutes
     ↓
50%
minimum 60 minutes
     ↓
100%
```

Rollback immediately when:

```text
error rate increases > 0.5 percentage points
OR
p95 latency increases > 20%
OR
any critical security/data-integrity alarm occurs
```

Temporal workers:

```text
Replay histories
    ↓
5% new executions
    ↓
25%
    ↓
50%
    ↓
Current / 100%
```

Current Temporal Worker Versioning is specifically intended to support routing/ramping new worker versions and rolling back while preserving compatible workflow execution. citeturn2search3

Model/prompt/retrieval changes:

```text
shadow
↓
5–10% user visible
↓
statistical gate
↓
larger ramp
```

Generated external-write tools may **not** shadow against real external resources. Their shadow phase uses mocks, provider dry-run APIs or isolated test accounts.

### Cost model

Every run records:

\[
COGS_{run} =
C_{model}
+C_{toolAPI}
+C_{Temporal}
+C_{EKS}
+C_{sandbox}
+C_{DB}
+C_{S3}
+C_{network}
+C_{observability}
\]

Each direct cost produces:

```text
provider
SKU
quantity
unit
unit price
timestamp
run
workspace
cost
```

Pricing is stored in a versioned catalog rather than embedded in prompts or hard-coded into routing logic.

Plan-level contribution:

\[
ContributionMargin =
\frac{
Revenue - DirectCOGS - PaymentFees
}{
Revenue
}
\]

Mature operating target:

```text
P50 paying-user contribution margin >= 75%
P90 user contribution margin         >= 50%
```

Before enough real usage exists to estimate those distributions, synthetic usage profiles require at least **30% cost headroom** between expected COGS and included compute allowance.

No plan may provide unbounded:

```text
Deep reasoning
frontier-model use
sandbox compute
paid tool/API usage
GPU compute
```

without metering or a hard economic limit.

Resource/Economic Router inputs:

```text
task quality requirement
risk class
user plan
remaining run budget
monthly workspace allowance
current queue load
model competence
model price
worker class
Spot eligibility
deadline
```

Possible decisions:

```text
use economical model
use high-reasoning model
increase agent count
reduce redundant agents
schedule background work
use Spot-compatible batch capacity
refuse expansion because marginal utility < marginal cost
require overage entitlement
```

This makes profitability an engineering constraint without allowing the Economic Router to violate safety or minimum-quality policy.

### Monitoring dashboards

**Service Health**

```text
requests
errors
latency
pod restarts
CPU/RAM
node pressure
DB pool wait
```

**Temporal**

```text
workflow failures
Activity retries
queue backlog
queue age
poller count
worker version
canary percentage
```

**Model Economics**

```text
requests/model
tokens/model
provider failures
p50/p95 latency
cost/run
routing decision
shadow comparison
```

**Memory**

```text
vector latency
FTS latency
Recall@n
nDCG@n
memory hit rate
invalidations
embedding backlog
```

**Reasoning Quality**

```text
golden score
evidence coverage
unsupported claim rate
Falsifier catch rate
calibration
Watcher quality
```

**Security & Actions**

```text
approvals
denials
duplicate suppression
IAM/secret alerts
sandbox violations
egress denials
```

**Evolution**

```text
active versions
candidate mutations
experiment samples
quality delta
cost delta
canary state
rollbacks
```

**Unit Economics**

```text
COGS by category
COGS/run
COGS/workspace
revenue cohort
P50 contribution margin
P90 contribution margin
budget exhaustion
```

## Architecture alternatives and research conclusions

The alternatives were evaluated on the basis of Continuum's expected workload rather than choosing technologies simply because they are popular.

| Concern | v1.2 choice | Alternative | Reconsider when |
|---|---|---|---|
| Compute | **EKS** | ECS/Fargate | Kubernetes operational toil produces no scheduling benefit |
| Database | **Neon Postgres** | RDS/Aurora PostgreSQL | network/compliance/throughput demands exceed Neon fit |
| Vector search | **pgvector HNSW** | dedicated vector DB | p95/recall/scale gate fails after tuning/read-scaling |
| Workflows | **Temporal Cloud** | self-host/custom queue | regulatory isolation or economics materially change |
| Event scaling | **KEDA + HPA** | HPA only | queue backlog does not correlate with required compute |
| Sandbox | **Firecracker-class** | Docker/hosted sandbox | Docker only trusted local; hosted provider after security validation |
| Data events | **SQS/S3 notifications first** | Kafka/Redpanda/MSK | durable replay/fanout/sustained stream requirements justify it |
| Analytics | **Postgres initially** | ClickHouse | analytical load harms OLTP or telemetry scale warrants separation |
| Agent framework | **OpenAI Agents adapter** | custom runtime | framework ceases to provide useful ergonomics |
| Memory | **Postgres + pgvector + graph edges** | Pinecone + Neo4j + Elastic | measured workload proves specialized stores necessary |

The decision **not to use Temporal as the generic high-volume data/event pipeline** is important. Temporal itself distinguishes durable business/process orchestration from very-high-throughput streaming and pure compute workloads. citeturn2search14 Large data therefore goes directly to S3 or appropriate data systems; Temporal carries control state and artifact references.

Likewise, pgvector remains a particularly attractive initial choice because it supports exact and approximate vector search, HNSW/IVFFlat indexing and hybrid-search patterns while keeping semantic search adjacent to relational state. citeturn7search0 This removes an entire distributed datastore from the first production architecture.

The Kubernetes architecture deliberately separates workloads because EKS allows different node-group capacity strategies and current Kubernetes autoscaling supports multiple/custom metrics; KEDA adds event-driven scaling down to zero for applicable workloads. citeturn18search0turn12search13turn12search1

Temporal Worker Controller should be integrated after the baseline worker Deployments and Worker Versioning behavior pass staging acceptance rather than making a controller another bootstrap dependency on day one. It is nevertheless the preferred mature Kubernetes worker-management layer now that Temporal has made it generally available. citeturn2search2

The Neon production design includes a special caution: branch-per-PR workflows are valuable for database E2E testing, but the Terraform provider selected in the reproducibility baseline is community-maintained and should therefore be pinned and surrounded by replacement/destruction checks rather than blindly upgraded. citeturn20search22turn21search13

The final architecture is therefore intentionally biased toward **fewer authoritative systems**:

```text
Postgres
  = knowledge

S3
  = large bytes

Git
  = executable capability

Temporal
  = durable execution

Kubernetes
  = replaceable compute
```

Everything else must justify its existence through measured need.

## Final release definition and open limitations

Continuum v1.2 is considered production-beta ready only when one end-to-end acceptance exercise successfully demonstrates all of the following:

```text
Complex user task
     ↓
Run accepted
     ↓
Temporal Workflow begins
     ↓
worker deliberately terminated
     ↓
workflow survives
     ↓
Context Compiler retrieves memory
     ↓
tenant isolation verified
     ↓
Planner creates decomposition
     ↓
independent agents investigate
     ↓
claims + evidence recorded
     ↓
seeded incorrect hypothesis introduced
     ↓
Falsifier catches it
     ↓
Synthesizer produces result
     ↓
confidence calibrated
     ↓
reversible external action proposed
     ↓
human approval
     ↓
action executed
     ↓
duplicate delivery intentionally injected
     ↓
one external effect only
     ↓
sandbox computation executed
     ↓
forbidden network path rejected
     ↓
memory/failure committed
     ↓
cost + trace lineage recorded
     ↓
Tool/Mutation candidate proposed
     ↓
quarantine
     ↓
eval
     ↓
shadow
     ↓
canary
     ↓
promotion
     ↓
rollback successfully demonstrated
     ↓
database/artifact recovery drill
```

The release is **not accepted** if passing the test requires:

```text
manual production database edits
untracked kubectl changes
an unversioned prompt
an unversioned tool
a bypass around Temporal
a shared AWS access key
a bypass around Action Broker
a bypass around human approval
a security/data-integrity waiver
```

Several values remain intentionally empirical rather than falsely precise:

**Exact Kubernetes requests/limits and node instance families** remain unset until load benchmarking establishes CPU/RAM behavior. AWS account/service quotas are unspecified and must be checked during Foundation.

**Exact Neon compute/autoscaling sizes** are unspecified until the 1M-memory retrieval benchmark and write/load profile exist.

**Exact production AWS region and secondary DR region** are unspecified because residency, customer location and organization policy have not been provided.

**Exact customer-facing prices** remain outside this engineering specification. The system is instead built to measure per-run and per-user COGS accurately enough that pricing can be set from observed economics.

**Exact self-improvement thresholds will eventually evolve.** The initial retrieval, routing and mutation coefficients are intentionally versioned hypotheses. They may change only through the evaluation/mutation process.

**Fully autonomous production self-modification is intentionally excluded from v1.2.** The architecture can generate, test, shadow and canary improvements, but production promotion remains controlled. That is the most important safeguard against turning “self-improvement” into self-degradation.

The resulting v1.2 specification is materially more implementation-ready than the original reference architecture: it fixes system ownership boundaries, data structures, vector strategy, execution topology, Temporal queues/retries, provider contracts, action security, artifact rules, Kubernetes topology, Terraform modules, CI/CD, telemetry, recovery, economic accounting, phase effort, SLOs, and quantitative promotion gates while preserving v1.1's original objective: **Continuum should accumulate verified knowledge, experience and executable capability without confusing plausibility with evidence or change with improvement.** fileciteturn0file0