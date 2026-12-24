# Agent handoff

Coordination state for the three agents. The registry (`work-packages/`,
`source-gaps.json`) stays authoritative; where this file disagrees, the registry wins.
`main` below is the commit this state was written against.

```json
{
  "schema_version": 1,
  "main": "173495f",
  "phase": "foundation",
  "verify": "PASS",
  "roles": {"orchestrator": "Ember", "implementation": "Claude", "verification": "Cursor"},
  "claims": [
    {"package": "FND-CICD-001", "owner": "Cursor", "branch": "cursor/fnd-cicd-001-8e82", "pr": 23, "exclusive_until": "merged"},
    {"package": "FND-OTEL-001", "owner": "Cursor", "branch": "cursor/fnd-otel-001-8e82", "pr": 25, "exclusive_until": "merged"}
  ],
  "blocked": [
    {"gate": "FND-TEMP3-G6", "reason": "requires SRC-003 resolved; no worker runs on a cluster"}
  ],
  "open_source_gaps": ["SRC-002", "SRC-003"]
}
```
