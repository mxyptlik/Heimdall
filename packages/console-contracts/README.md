# @heimdall/console-contracts — `/console/v1` management contracts (FE010)

> The gateway described here was removed on 2026-12-24. Pages under `/console` and `/admin` have no server until they are connected to `apps/api`. Pages under `/workspaces` use it already.

Versioned management/control-plane contracts used by the browser console and the gateway's
management API. This is the **presentation boundary** over the gateway modular monolith: sessions
and scoped keys, never a second business backend. Inference request/result DTOs stay in
`@heimdall/contracts` and are deliberately not redefined here.

## What is defined

- Single schema source: [`src/schemas/console.v1.json`](src/schemas/console.v1.json) (`$defs`).
- Operation map: [`src/schemas/operations.v1.json`](src/schemas/operations.v1.json) — 36 operations
  under `/console/v1/*`, each with an auth mode, request/response schema names and typed errors.
- Generated artifacts (do not edit): `src/generated/{types,root-schema,operation-ids}.ts`,
  `openapi/{components,operations}.json`.
- Runtime validation (`validate.ts`, Ajv draft 2020-12 strict) and the error vocabulary
  (`errors.ts`, code → HTTP status + retryability).

## Commands

```bash
pnpm --filter @heimdall/console-contracts generate    # write generated artifacts
pnpm --filter @heimdall/console-contracts gen:check   # fail on drift
pnpm --filter @heimdall/console-contracts typecheck
pnpm --filter @heimdall/console-contracts test
```

## Boundaries this package enforces

- **No business logic.** It validates and types; the gateway owns authorization, persistence and
  accounting.
- **No server internals.** The boundary checker forbids importing `@heimdall/gateway`,
  `deepseek-harness`.
- **No secret redefinition of inference DTOs.** `policyRule` is a pass-through; the authoritative
  rule schema is `@heimdall/contracts#policyRule`, validated server-side.
- **Safe projections only.** `sessionContext`, `modelView`, `connection`, `apiKey` and
  `featureFlagProjection` are the shapes a browser may see.

## Deliberate design points

- Roles are `owner | admin | developer | viewer`; `sessionContext` carries the role and the client
  never supplies it.
- `apiKeyIssued` is the only shape with a `secret`; list/read shapes have no secret field and reject
  one as an unknown property.
- `demoCheckoutRequest` has no field that could move real funds or widen a real cap, and demo
  responses carry `demoOnly`/`notice`.
- `connection` separates provider/model identity from endpoint config and never returns a secret.
- Unknown values are explicit (`availability: unknown`, `evidenceKind: unknown`, nullable costs);
  mixed-currency summation is surfaced, not silently performed.
