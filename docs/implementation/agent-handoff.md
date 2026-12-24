# Agent handoff

Coordination state for the three agents. The registry (`work-packages/`,
`source-gaps.json`) stays authoritative; where this file disagrees, the registry wins.
`main` below is the commit this state was written against.

```json
{
  "schema_version": 1,
  "main": "e5da43e",
  "phase": "foundation",
  "verify": "PASS",
  "roles": {"orchestrator": "Ember", "implementation": "Claude", "verification": "Cursor"},
  "claims": [
    {"package": "FND-CICD-001", "owner": "Claude", "slice": "secret and dependency scans", "exclusive_until": "merged"}
  ],
  "completed_recently": ["FND-DB-001"],
  "unclaimed_eligible": ["FND-DB-DOMAIN", "FND-INFRA-001", "FND-OTEL-001", "FND-UI-001"],
  "blocked": [
    {"gate": "FND-TEMP3-G6", "reason": "requires SRC-003 resolved; no worker runs on a cluster"}
  ],
  "open_source_gaps": ["SRC-002", "SRC-003"]
}
```
