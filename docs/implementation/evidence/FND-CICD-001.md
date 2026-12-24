# Evidence — FND-CICD-001 (partial; no gate is passed)

Work package: CI/CD pipeline and release gates. Status is `in_progress`.
This slice does not touch `FND-DB-001` or `FND-TEMP3-G6`.

## What exists

| Item | Where |
|---|---|
| v1.2 gate order, independently authored | `docs/implementation/cicd-policy.json` |
| Verifier: policy ↔ v1.2 report ↔ workflow ↔ Dockerfile | `scripts/verify_cicd_pipeline.py` |
| Ordered pipeline through image build | `.github/workflows/foundation-cicd.yml` |
| JSON Schema validation of work packages | `scripts/validate_json_schemas.py` |
| Digest-pinned multi-stage image | `infra/docker/Dockerfile` |
| TypeScript canary for gate 4 | `tools/cicd_typecheck_canary.ts`, `tsconfig.json` |
| Mutation tests | `tests/unit/test_cicd_pipeline.py`, `tests/unit/test_cicd_pipeline_mutations.py` |
| Tooling choices not stated by v1.2 | `docs/adr/0014-cicd-scanner-and-image-tooling.md` (Proposed) |

Deferred Foundation gates, recorded rather than faked:

- `previous-release migration` — blocked on `FND-DB-DOMAIN`; no prior revision exists.
- `Terraform fmt/validate/plan` — blocked on `FND-INFRA-001`; `infra/terraform` has no `.tf` modules.

## Verified by executing (local)

TDD RED, before the policy, workflow, or verifier existed:

```
python -m unittest tests.unit.test_cicd_pipeline tests.unit.test_cicd_pipeline_mutations -v
FAILED (failures=3, errors=13)
```

GREEN after implementation:

```
python -m scripts.verify_cicd_pipeline
CI/CD pipeline matches the v1.2 gate order through image build.

python -m unittest tests.unit.test_cicd_pipeline tests.unit.test_cicd_pipeline_mutations -v
Ran 9 tests ... OK
```

Sabotage: disabling the digest-pin regular expression made
`unpin the container base image digest` pass the mutation suite. The verifier
was restored. Changing the TypeScript canary to `"no"` made `tsc --noEmit` fail
with `TS2322`; restored, `tsc` passed.

Other local results:

- `gitleaks detect`: no leaks
- `helm lint` / `helm template`: pass
- `kube-linter lint` on the rendered worker chart: no lint errors after preferred
  pod anti-affinity was added for pools with floor > 1
- `python -m scripts.validate_json_schemas`: pass
- Temporal replay: 2 tests OK
- Image build: `continuum-foundation:ci` digest
  `sha256:791f2868f0e76e483079f1863348792e23a54944807368efa1ccb82c59a07360`
- Syft SPDX SBOM: 101 packages
- `trivy fs` of the repository (`.venv` skipped): 0 High/Critical
- `trivy config infra`: 0 High/Critical
- `trivy image --severity HIGH,CRITICAL --exit-code 1 --ignore-unfixed`: **exit 1**

## Why no gate passes

| Gate | Status | Reason |
|---|---|---|
| `FND-CICD-G1` | PENDING | Gate order through image build is encoded, but previous-release migration and Terraform are deferred, so the v1.2 sequence through image build is not fully executing. |
| `FND-CICD-G2` | PENDING | Local digest and SBOM exist, and replay tests pass, but this PR's CI log has not yet quoted the replay, digest, and SBOM assertions. A local image id is not the merge-gate evidence. |
| `FND-CICD-G3` | PENDING | The release-candidate image still has unwaived High/Critical findings: base-image `msgpack` / `setuptools` / `urllib3`, and `zip` crates recorded in `temporalio==1.31.0`'s bundled `Cargo.lock`. `temporalio` is pinned exactly; bumping it is a contract change. No waiver is recorded. |

## Scan findings that keep G3 open

Image scan, High/Critical, unfixed ignored:

- `msgpack` 1.1.2 — CVE-2026-114613, GHSA-6v7p-g79w-8964 (HIGH)
- `setuptools` 70.3.0 — CVE-2025-47273 (HIGH)
- `urllib3` 2.7.0 — CVE-2026-97687, CVE-2026-97689 (HIGH)
- `zip` 8.6.0 in `temporalio/bridge/Cargo.lock` — CVE-2026-115905 (CRITICAL), CVE-2026-115907/908/909 (HIGH)

The first single-stage image also shipped `uv==0.8.17` (GHSA-hq85-5cpj-mr62, CRITICAL).
The multi-stage rebuild removed that finding. The remaining findings are unwaived.

## Out of scope

- `FND-DB-001`, `packages/continuum_db/`, `tests/integration/database_bootstrap.sql`
- `FND-TEMP3-G6`, SRC-002, SRC-003
- Merge: human gate remains in force (`CONT-LOCAL-GOV-002`)
