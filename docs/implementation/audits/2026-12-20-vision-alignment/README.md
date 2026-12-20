# Vision-alignment review — 2026-12-20

Question asked: is everything documented, does it follow the original vision, and
is it drifting?

**Short answer.** The parts that were built follow the source closely, and where
they depart from it the departure is written down. The larger risk is not drift
but *thin transcription*: the repository's registry carries **7 requirements**
against a specification with dozens of numeric gates, so most of the original
vision is not yet machine-checked at all. Nothing below is fixed by this review;
it is a list of what exists, what is missing, and what is yours to decide.

## Sources compared

| Source | How it was read |
|---|---|
| v1.2 Implementation Specification report (`deep-research-report.md`, 2,619 lines) | Lines 1–2,330 in full; 2,330–2,619 (cost model, alternatives, release definition, open limitations) read; not every sentence cross-checked |
| v1.2 PDF (62 pp) | Converted to text and spot-checked against the report: key strings (`8,000`, `5/25/50/100`, `continuum-prod`, `Recall@20`, `unauthorized external effects`) occur the same number of times. Treated as the same document; **not read page by page** |
| Reference architecture PDF (`Continuum.pdf`, 85 pp) | Opening and the five principles (§2.1–2.5) read; the rest not read |
| Visualization deck (`.html`) | Read in full. A summary of the above, so not used as a source |

None of these four files is in the repository. The provenance tags in
`docs/spec/` (`[V12]`, `[V11]`) therefore cite documents a reader of the repo
cannot open.

## Verified to match (by running a comparison, not by reading)

- **Core tables:** all 25 the report names exist in the derived schema. One extra,
  `event_schemas`, is a labelled decision (ADR-0004).
- **Event fields:** all 17 the report lists are present on `continuum.events`.
- **Retry policies:** the four policies (model 2/2.0/20/3, I/O 1/2.0/30/5,
  side-effect 2/2.0/30/3, sandbox 5/2.0/30/2) equal the report's, field by field.
- **Continue-As-New threshold:** 8,000 events, as stated.
- **Queues, priorities, fairness weights:** reconciled to §7.1 by `FND-TEMP-003`;
  the one extension (`continuum.foundation`) is approved by ADR-0011.
- **Tenant isolation:** policy on every tenant table, `FORCE`, application role
  without `BYPASSRLS`, transaction-scoped context. Executed by `FND-TENANT-001`.
- **Seven phases, in order, each with a predecessor and autonomy disabled.**

## Gaps: in the source, not captured in the repository

Ordered by how much of the vision each leaves unguarded.

1. **Most requirements are not in the registry.** `requirements.json` has 7
   entries. The report's *Universal gates* (11 rows), *Component gate matrix*
   (16 rows), *Golden and adversarial suites* (13 corpora), *Production SLOs*, and
   *Release definition* ("not accepted if…" list) have no requirement IDs. A
   requirement with no ID cannot be traced to a package or a gate, so it cannot
   drift visibly — it can only be forgotten.
2. **Phase gates 2–7 are one generic sentence each.** `phases.json` holds a single
   `PH-*-G1` per phase. The numbers that define those phases (golden success
   ≥85%, Recall@20 ≥0.85, ECE ≤0.08, falsifier ≥90%, 0/10,000 unauthorized
   effects, …) appear nowhere in the registry. For Foundation, several numeric
   gates *are* carried by packages (`FND-DR-001`, `FND-OTEL-001`, `FND-DB-001`,
   `FND-ART-001`, `FND-INFRA-001`, `FND-CICD-001`), but nothing ties them back to
   the Foundation hard-gate table as a set.
3. **Gates with no home found:** "protected `main`", "cost telemetry before paid
   exposure", and "tested staging rollback" as universal gates were not found in
   any package's gates (a search for the phrases returned nothing).
4. **The five non-negotiable principles are not stated anywhere in the repo.**
   `CLAUDE.md` paraphrases one line. The principles are what a future change
   should be judged against; today they live only in a PDF outside the repository.
5. **Temporal environment table not recorded:** `continuum-dev` / `-staging` /
   `-prod` with 3 / 7 / 30-day retention and HA only in production appears in no
   code, manifest or package.
6. **Worker Versioning ramp (5 → 25 → 50 → 100, rollback at each stage) and the
   canary rollback triggers (+0.5 pp errors, +20% p95) are not encoded.**
   `WORKER_VERSIONING` records only `rollback_supported` and a strategy name.
7. **Provider baseline not recorded:** Terraform 1.14.0, AWS 6.60.0, Kubernetes
   1.36, Helm 3.2.0, Temporal Cloud 1.5.0, community Neon 0.15.0, and the rule
   "no `terraform init -upgrade` in auto-approved CI". `infra/` is empty
   (`.gitkeep` only), which is expected before `FND-INFRA-001`, but the baseline
   it must meet is not written into that package.

## Departures from the source that are recorded

These are deliberate and have ADRs. They are listed so you can confirm each one
still matches the vision, because the report does not say them:

- **No deletes of domain rows** (ADR-0003). The report's DDL uses `ON DELETE
  CASCADE`; the repository forbids deletion. This follows the report's own
  statement that invalidation is "stateful rather than deletion … preserves
  historical reasoning", so it is consistent with the vision even though it
  contradicts the example DDL.
- **Event payloads carry references, not content** (ADR-0004) and a fail-closed
  `event_schemas` registry that ships empty.
- **Every tenant row names its workspace; the shared built-in agent catalogue
  was dropped** (ADR-0006). This is the departure most worth a second look.
- **Composite tenant foreign keys, `users`/`models` not workspace-scoped**
  (ADR-0006, ADR-0009).
- **`continuum.foundation` queue kept as an extension** (ADR-0011).

I did not re-read each ADR against the report line by line for this review.

## Not drift, but open

Values the source itself leaves open and the repository has not invented:
`continuum.sandbox` hard maximum, fairness-key encoding, production AWS region,
Neon compute sizes, Kubernetes requests/limits. The 10,000-attempt tenant gate
and the five Temporal server tests are not yet executed (see `FND-DB-001`,
`FND-TEMP3-G6`).

## Suggested next steps (none taken)

1. ~~Commit the four source documents under `docs/source/`~~ — done after this
   review was written; see `docs/source/README.md`. The gaps above that said the
   sources were absent from the repository are now resolved for provenance only;
   the tags in `docs/spec/` have not been re-pointed at specific files.
2. A tracing package that transcribes the Universal gates, Component gate matrix,
   suites, SLOs and Release definition into `requirements.json`, and each phase's
   numeric gates into `phases.json`, with the verifier rejecting a gate that
   names no requirement.
3. A short `docs/PRINCIPLES.md` with the five principles verbatim, cited.
4. Add the Temporal environment table and the 5/25/50/100 ramp to
   `temporal-policy.json` so the verifier guards them.
5. Add the provider baseline to `FND-INFRA-001`'s gates.
