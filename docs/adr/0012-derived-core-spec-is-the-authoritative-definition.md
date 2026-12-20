# ADR-0012: The derived core specification is the authoritative definition if the original is never found

- **Status:** Accepted
- **Accepted:** 2026-12-20, by the repository owner, who instructed acceptance directly in the review session ("I accept ADR-0012") after reading this ADR. Claude drafted it and did not accept it.
- **Date:** 2026-12-20
- **Related:** `SRC-001`; `FND-SPEC-001`, `FND-SPEC-002`; issue #2; ADR-0001..0011; `CONT-LOCAL-GOV-001`
- **Requested by:** the repository owner, who searched and does not expect to obtain the original v1.2 machine-readable core artifact. Claude drafted this and did not accept it.

## Context

The v1.2 report links a machine-readable core artifact that was generated in a session and
never persisted. `SRC-001` already records it as unrecoverable and is resolved under issue #2's
second criterion (reconstructed and ADR-approved). The owner has now searched everywhere and
expects it never to appear. A second independent reconstruction was uploaded
(`docs/source/second-opinion-reconstruction/`); it says of itself that it is reconstructed from
the PDF, so it is not the original either.

Today `docs/spec/` is described as a stopgap reconstruction. If the original will not come back,
"stopgap" is the wrong word: the project needs a stated answer to "what defines the core
schema when the report and `docs/spec/` disagree or the report is silent?".

## Decision

1. **`docs/spec/*.derived.*` plus its accepted ADRs is the authoritative definition of the core
   schema, event contract and Temporal definitions.** Where the v1.2 report states something
   (`[V12]`), the report wins and a conflict is a defect in `docs/spec/`. Where it is silent, the
   derived spec as modified only through accepted ADRs defines behaviour.
2. **Nothing becomes `[V12]` or `[V11]` by being authoritative.** Tags describe provenance, not
   authority. `CONT-LOCAL-GOV-001` is unchanged: reconstructed behaviour is never presented as
   recovered specification text.
3. **Other reconstructions are comparison material only.** `docs/source/second-opinion-reconstruction/`
   may inform an ADR but cannot be cited as a source for any tag.
4. **If the original ever surfaces,** it is diffed against `docs/spec/`; each difference is
   resolved by an ADR, not by silent replacement. `SRC-001` is reopened only if the original
   contradicts a `[V12]`-tagged declaration.

## Consequences

- Future work stops treating the artifact as a pending replacement.
- No tag, schema, test or gate changes. This ADR changes how the existing artifacts are described.
- Risk: calling a reconstruction authoritative can be misread as "recovered". Mitigation: point 2,
  and the `STATUS: DERIVED RECONSTRUCTION` banner stays in `docs/spec/`.

## Not decided here

Whether ADR-0006's removal of the shared model/agent catalogue matches v1.2. That needs the
report's wording and is tracked separately (see the second-opinion diff).
