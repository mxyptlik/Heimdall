# Standing user preferences and project instructions

## Language and framework decisions

The user normally writes Python and prefers Python with FastAPI for backends. Do not select a different primary implementation language or backend framework without explicitly asking the user first. Acceptance of broad engineering recommendations is not approval for an undisclosed stack choice. Make foundational technology choices visible before implementation, rather than burying them in a plan.

TypeScript is acceptable for the TypeScript SDK and integrations whose host interfaces require it. Do not infer backend-language preference from an SDK or an integration host.

## Heimdall sequencing — explicit user decision, 2026-12-22

Build the backend in Python with FastAPI now, in `apps/api`, following `docs/architecture-v2.md`. This supersedes the 2026-09-22 decision to finish the TypeScript build first. The web console stays TypeScript. On 2026-12-24 the user asked for the old TypeScript to be removed except the console and frontend; it is kept at the git tag `old-typescript`.

Each part must be verified in Python on its own; TypeScript completion evidence does not establish Python completion.

## Decision model — explicit user decision, 2026-12-22

Use other companies' decision models through their APIs for now, open or closed; the user has no hardware to run one. Keep the model swappable and do not centre the design on one vendor. Build Heimdall's own predictor only once there is enough logged outcome data, so log every choice and its outcome from the start.

Read `brain.md`, `docs/architecture-v2.md`, and the current review before implementing. Preserve unrelated work and keep progress/evidence records accurate.

Before handing work over, follow `docs/builder-checklist.md`.
