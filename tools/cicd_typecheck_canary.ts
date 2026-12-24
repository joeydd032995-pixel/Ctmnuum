// Arms the TypeScript half of v1.2 CI gate 4 until application TypeScript exists.
// A type error here fails `tsc --noEmit`. [DECISION: ADR-0014]
export const cicdTypecheckCanary: "ok" = "ok";
