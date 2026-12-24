# Evidence — FND-CICD-001 (partial; no gate is passed)

Work package: CI/CD pipeline and release gates. Status is `in_progress`.
This slice does not touch `FND-TEMP3-G6`.

## What exists

| Item | Where |
|---|---|
| v1.2 gate order, independently authored | `docs/implementation/cicd-policy.json` |
| YAML-parsed verifier | `scripts/verify_cicd_pipeline.py` |
| Ordered pipeline through image build | `.github/workflows/foundation-cicd.yml` |
| JSON Schema validation of work packages | `scripts/validate_json_schemas.py` |
| Digest-pinned multi-stage image | `infra/docker/Dockerfile` |
| Explicit High/Critical waivers | `infra/trivy/release-candidate.ignore` |
| Mutation tests, including the six scanner/job bypasses | `tests/unit/test_cicd_pipeline_mutations.py` |
| Tooling choices not stated by v1.2 | `docs/adr/0014-cicd-scanner-and-image-tooling.md` (Proposed) |

Deferred Foundation gates, recorded rather than faked:

- `previous-release migration` — blocked on `FND-DB-DOMAIN`; no prior revision exists.
- `Terraform fmt/validate/plan` — blocked on `FND-INFRA-001`; `infra/terraform` has no `.tf` modules.

## Verified by executing (local)

TDD RED for the six Claude mutations, before the YAML verifier existed:

```
python -m unittest tests.unit.test_cicd_pipeline_mutations.CicdPipelineMutationTests.test_every_mutation_is_rejected_for_its_own_reason -v
FAILED (failures=6)
neutralize gitleaks with || true was accepted
replace gitleaks with echo was accepted
let trivy config succeed with --exit-code 0 was accepted
let trivy image succeed with --exit-code 0 was accepted
continue-on-error on the secret-scan job was accepted
if: false on the secret-scan job was accepted
```

GREEN after the YAML parser and exact-command checks:

```
python -m scripts.verify_cicd_pipeline
CI/CD pipeline matches the v1.2 gate order through image build.

python -m unittest tests.unit.test_cicd_pipeline tests.unit.test_cicd_pipeline_mutations -v
Ran 9 tests ... OK
```

Sabotage: removing the exact-command loop made the four scanner-command
mutations pass again. The verifier was restored and the suite passed.

Local image and scanner results on this head, before CI:

- digest `sha256:706b1225a6f35b788d69fbf50564048733b33a1a2e0f512be6603a84f5c5b6c1`
- Syft SPDX SBOM written and non-empty
- `trivy image ... --ignorefile infra/trivy/release-candidate.ignore` exit 0
- the same scan without the ignore file exit 1
- planted `ghp_` token made gitleaks exit 1
- planted `requests==2.19.0` made trivy exit 1

Download pins, verified against the published checksum files where the
project publishes one:

| Tool | sha256 |
|---|---|
| gitleaks 8.21.2 linux x64 | `5bc41815076e6ed6ef8fbecc9d9b75bcae31f39029ceb55da08086315316e3ba` |
| kube-linter 0.7.2 linux tar.gz | `8a0f8ba6c28910acd4886cc4d501ed32f3d404a53ac5e72c45a0dd893fcadb03` |
| Trivy 0.77.0 Linux-64bit | `c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6` |
| Syft 1.18.1 linux amd64 | `066c251652221e4d44fcc4d115ce3df33a91769da38c830a8533199db2f65aab` |

kube-linter 0.7.2 does not publish a checksums file; the pin is the digest of
the release tarball fetched over HTTPS.

## Why no gate passes yet

CI on the new head has not finished. Local results are not merge-gate evidence.

| Gate | Status | Reason |
|---|---|---|
| `FND-CICD-G1` | PENDING | Gate order through image build is encoded, but previous-release migration and Terraform remain deferred. |
| `FND-CICD-G2` | PENDING | Local digest and SBOM exist; this head's CI log has not yet quoted replay, digest, and SBOM. |
| `FND-CICD-G3` | PENDING | Remaining High/Critical findings are listed as explicit waivers below; CI has not yet run the ignore-file scan. |

## Explicit waivers

`--ignore-unfixed` is gone. The image scan uses
`infra/trivy/release-candidate.ignore`.

Waived because the current `python:3.13-slim` digest has no fixed Debian
package: `CVE-2025-69720`, `CVE-2026-119373`, `CVE-2026-119374`,
`CVE-2026-119379`, `CVE-2026-119586`, `CVE-2026-146838`, `CVE-2026-154739`,
`CVE-2026-154740`, `CVE-2026-16742`, `CVE-2026-54369`, `CVE-2026-76642`,
`CVE-2026-78408`, `CVE-2026-78409`, `CVE-2026-78410`, `CVE-2026-91094`,
`CVE-2026-9538`.

Waived because `temporalio==1.31.0` is a contract pin and its bundled
`bridge/Cargo.lock` records `zip` 8.6.0: `CVE-2026-115905` (CRITICAL),
`CVE-2026-115907`, `CVE-2026-115908`, `CVE-2026-115909`.

The pip-vendored `msgpack` / `setuptools` / `urllib3` findings were removed by
deleting unused pip from the runtime image, not waived.

## Out of scope

- `FND-TEMP3-G6`, SRC-002, SRC-003
- Merge: human gate remains in force (`CONT-LOCAL-GOV-002`)
