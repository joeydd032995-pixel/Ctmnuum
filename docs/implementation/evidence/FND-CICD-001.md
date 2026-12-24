# Evidence — FND-CICD-001 (in progress; no gate passes yet)

## Slice 1: secret scan and Python dependency scan

| v1.2 pipeline gate | State |
|---|---|
| 2 secret scan | `secret-scan` job in `quality.yml`, ahead of format/lint. Scans the tree, **not git history** |
| 14 dependency scan | `dependency-scan.yml`: every locked Python dependency. No Node dependencies exist to audit |
| 14 container / IaC scan | not implemented |

Each job first plants a fake key, or a known-vulnerable pin, and fails if the scanner
does not report it. Local run on 2026-12-24: tree scan exit 0, planted key exit 1;
audit of the lock reported no known vulnerabilities, `jinja2==2.4.1` exit 1.

## Still missing for the gates

- **G1:** gates 6–8 (JSON Schema, fresh and previous-release migrations; no migrations
  exist until `FND-DB-DOMAIN`), 12 (Kubernetes policy), 13 (Terraform; no code until
  `FND-INFRA-001`), container and IaC scanning, TypeScript typecheck.
- **G2:** no worker image, digest or SBOM yet. Temporal replay runs on pull requests;
  whether branch protection requires it has not been checked.
- **G3:** no release candidate exists.
