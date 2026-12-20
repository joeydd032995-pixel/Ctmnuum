-- Canonical tenant-table inventory (WP-03.1).
--
-- This is the registry the isolation tests are driven from. It is compared with
-- the catalog by tenant_isolation_structural.sql, so a table added to the schema
-- without being registered here fails the build instead of silently escaping
-- every isolation test. The list is deliberately written out, not derived from
-- the catalog: a derived list would register whatever the schema happens to
-- contain, which is exactly the thing the comparison exists to catch.
--
-- Provenance: the nine tables the audit named (workspaces, memories, runs,
-- events, claims, tool_executions, artifacts, workspace_members, evidence) are
-- a subset. The schema's own tenant_tables list in section 16 is 22 tables plus
-- the workspaces root; all 23 are registered. [DERIVED]
CREATE TEMP TABLE tenant_inventory (
    table_name    text PRIMARY KEY,
    tenant_column text NOT NULL
);

INSERT INTO tenant_inventory (table_name, tenant_column)
SELECT t, 'workspace_id'
  FROM unnest(ARRAY[
        'workspace_members','runs','agents','agent_versions','model_metrics',
        'evidence','claims','claim_evidence','memories','memory_embeddings',
        'memory_edges','failures','tools','tool_versions','tool_executions',
        'evaluations','evaluation_results','mutations','mutation_evaluations',
        'artifacts','cost_events','events'
  ]) AS t;

-- The tenant root is keyed on its own id.
INSERT INTO tenant_inventory VALUES ('workspaces', 'id');

-- Not workspace-scoped; governed by grants, never by a tenant policy.
CREATE TEMP TABLE non_tenant_inventory (table_name text PRIMARY KEY);
INSERT INTO non_tenant_inventory VALUES ('users'), ('models'), ('event_schemas');
