# Standing user preferences and project instructions

## Language and framework decisions

The user normally writes Python and prefers Python with FastAPI for backends. Do not select a different primary implementation language or backend framework without explicitly asking the user first. Acceptance of broad engineering recommendations is not approval for an undisclosed stack choice. Make foundational technology choices visible before implementation, rather than burying them in a plan.

TypeScript is acceptable for the TypeScript SDK and integrations whose host interfaces require it. Do not infer backend-language preference from an SDK or an integration host.

## Heimdall sequencing — explicit user decision, 2026-09-22

Complete the existing TypeScript build first, including correcting review defects and satisfying the implementation plan's acceptance criteria. Then migrate the backend to Python with FastAPI. Do not start the migration during the current TypeScript build, and do not treat the user's earlier objection as an instruction to abandon that build: this later sequencing decision supersedes it.

The future migration must preserve the accepted product behavior and contracts and be independently verified; TypeScript completion evidence does not automatically establish Python completion. No migration version number or detailed migration plan has been assigned yet.

Read `brain.md`, `docs/implementation-plan.md`, and the current review before implementing. Preserve unrelated work and keep progress/evidence records accurate.
