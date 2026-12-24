# ADR-0014: CI scanner, image, and TypeScript canary choices not stated by v1.2

- **Status:** Proposed
- **Date:** 2026-12-24
- **Related:** `FND-CICD-001`; `CONT-LOCAL-GOV-001`; v1.2 CI/CD table

## Context

v1.2 states the CI/CD gate order, including secret scan, dependency/container/IaC
scan, and immutable image + SBOM. It does not name the scanner, SBOM generator,
base image, or how to typecheck a repository that does not yet contain
application TypeScript.

## Decision

These are implementation choices, not recovered v1.2 text:

| Choice | Value | Why |
|---|---|---|
| Secret scan | gitleaks 8.21.2 | Detects committed credentials; can fail. |
| Dependency / container / IaC scan | Trivy 0.77.0 | Covers the three scan classes named by gate 14. |
| SBOM | Syft 1.18.1 | Produces an SPDX SBOM for the built image. |
| Kubernetes policy | kube-linter 0.7.2 | Policy checks, distinct from kubeconform schema validation. |
| Base image | `python:3.13-slim` pinned by digest | Matches `.python-version`; digest makes the pull immutable. |
| TypeScript canary | `tools/cicd_typecheck_canary.ts` | Gate 4 names TypeScript typecheck; without a typed file `tsc` has nothing to check. |

`FND-CICD-G1` stays PENDING while previous-release migration (`FND-DB-DOMAIN`)
and Terraform (`FND-INFRA-001`) remain deferred. This ADR does not accept itself.

## Consequences

Changing a pinned tool version or the base-image digest needs a subsequent ADR
or an update to this one. Scan findings of Critical or High block `FND-CICD-G3`
unless waived in the evidence file with a reason.
