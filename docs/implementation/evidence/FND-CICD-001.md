# Evidence — FND-CICD-001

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

## CI evidence

Pull request #23, head `7724b4e27d408f22bd03e21297ce67845936e710`, 2026-12-24.
Workflow "Foundation CI/CD", run
`https://github.com/joeydd032995-pixel/Ctmnuum/actions/runs/51473721751`.
All 12 Foundation CI/CD jobs concluded `success`. Control-plane job
`verify-control-plane` (job id `159069439581`) printed:

```
Implementation control plane governance verification: PASS
```

**Secret scan** — job `secret scan` (job id `159069117986`):

```
/tmp/gitleaks.tgz: OK
INF 131 commits scanned.
INF no leaks found
WRN leaks found: 1
```

The last line is the planted `ghp_` canary. The step is written so a zero
exit from that scan fails the job.

**Unit tests and verifier** — job `unit/property tests` (job id `159069484619`):

```
Ran 28 tests in 0.313s
OK
test_every_mutation_is_rejected_for_its_own_reason ... ok
Ran 20 tests in 4.853s
OK
CI/CD pipeline matches the v1.2 gate order through image build.
```

**Temporal workflow replay** — job `Temporal workflow replay` (job id `159070473753`):

```
test_current_history_records_patch_marker_and_replays ... ok
test_current_workflow_replays_pre_patch_history ... ok
Ran 46 tests in 7.404s
OK
```

**Kubernetes policy** — job `Kubernetes policy validation` (job id `159071373504`):

```
/tmp/kube-linter.tgz: OK
No lint errors found!
```

**Dependency / IaC scan** — job `dependency/container/IaC scan` (job id `159072025334`):

```
/tmp/trivy.tgz: OK
│ uv.lock │  uv  │        0        │    -    │
│ docker/Dockerfile                             │ dockerfile │         0         │
│ helm/continuum-workers/templates/workers.yaml │    helm    │         0         │
Total: 1 (HIGH: 1, CRITICAL: 0)
│ requests │ CVE-2018-18074 │ HIGH     │ fixed  │ 2.19.0            │ 2.20.0        │
```

The canary line is the planted `requests==2.19.0` tree. The step fails the
job if that scan exits zero.

**Immutable image + SBOM** — job `immutable image + SBOM` (job id `159072187721`):

```
/tmp/syft.tgz: OK
/tmp/trivy.tgz: OK
digest=sha256:0ce1b5aec7d16a3ba4d0706e7156be15fc691140fb51fc2412220a0e524f0403
sha256:0ce1b5aec7d16a3ba4d0706e7156be15fc691140fb51fc2412220a0e524f0403
INFO	Some vulnerabilities have been ignored/suppressed. Use the "--show-suppressed" flag to display them.
│ continuum-foundation:ci (debian 13.8)                                            │   debian   │        0        │    -    │
│ app/.venv/lib/python3.13/site-packages/temporalio/bridge/Cargo.lock              │   cargo    │        0        │    -    │
Artifact continuum-foundation-sbom has been successfully uploaded! Final size is 311788 bytes. Artifact ID is 17723320060
```

`test -s` on the SPDX file ran before upload; the job would have failed if
the SBOM were empty.

## Gate status

| Gate | Status | Reason |
|---|---|---|
| `FND-CICD-G1` | PENDING | Required jobs through image build ran on `7724b4e`, but previous-release migration and Terraform remain deferred in the v1.2 order. |
| `FND-CICD-G2` | PASS | CI recorded digest `sha256:0ce1b5aec7d16a3ba4d0706e7156be15fc691140fb51fc2412220a0e524f0403`, uploaded a 311788-byte SPDX SBOM, and Temporal replay ran 46 tests OK. |
| `FND-CICD-G3` | PASS | Image scan with `infra/trivy/release-candidate.ignore` reported 0 remaining High/Critical findings. The waived IDs are listed below. |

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
