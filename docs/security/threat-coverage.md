# Threat coverage (T050)

Each threat from the task card maps to concrete assertions in the automated
suites. `apps/gateway/test/threat-model.test.ts` is the threat-focused suite;
entries marked _(existing)_ point at coverage that already lived elsewhere and
is relied on here rather than duplicated.

| Threat                                      | Concrete assertion                                                                                                                                                                                                                | Location                                                                                                     |
| ------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| Tenant isolation                            | Keys verify only for their tenant; cross-tenant policy lookups return null; tenant A's key using tenant B's policy ref gets 403 `POLICY_DENIED`; own ref gets 200.                                                                | `threat-model.test.ts`; _(existing)_ `http-routes.test.ts`, `access-store.test.ts`                           |
| Token replay/tamper                         | Signature flip, tenant/candidate/digest/policy/catalog mismatch, and expiry all refuse; the untampered token verifies; single-use is enforced by routing claims.                                                                  | `threat-model.test.ts`; _(existing)_ `prepared-token.test.ts`                                                |
| Malicious schemas/prompts/tool descriptions | Prompt-injection text in a tool description changes nothing about visibility: the real essential tool is selected, the injected tool is omitted under budget; schema validation rejects malformed uploads.                        | `threat-model.test.ts`; _(existing)_ `tool-ablation.test.ts`, `packages/contracts` schema tests              |
| Credential redaction                        | 413/400/403 bodies contain no API key, no `postgresql://` URL, no database name; `/metrics` carries no key, URL, or tenant id.                                                                                                    | `threat-model.test.ts`; _(existing)_ `metrics.test.ts`, `access-store.test.ts`, `openrouter-adapter.test.ts` |
| Classifier egress denial                    | Denied egress means zero judge calls and a degraded bundle; hard controls stay: with an egress policy candidates cannot satisfy, every candidate is ineligible with `endpoint_not_permitted`.                                     | `threat-model.test.ts`; _(existing)_ `understanding-service.test.ts`                                         |
| Provider endpoint injection                 | Candidates whose endpoints point outside policy egress are all ineligible.                                                                                                                                                        | `threat-model.test.ts`; _(existing)_ `eligibility.test.ts`                                                   |
| Parser bounds                               | Request bodies over 1 MB return 413, malformed JSON returns 400 (both as Heimdall envelopes); provider frame parsing uses the contract fixtures with malformed frames skipped, never guessed.                                     | `threat-model.test.ts`; _(existing)_ `packages/contracts/test/stream.test.ts`, `sdk` parity suites           |
| Database outage                             | With unreachable stores, readiness is `not_ready` and route requests fail 5xx with an envelope; a live app on the same data then serves 200 — the outage is never cached as a permanent negative.                                 | `threat-model.test.ts`                                                                                       |
| Stale catalog                               | Without an active snapshot, readiness is `not_ready` and routes return 503 `CATALOG_STALE`; after publication, readiness is `ready` and routes return 200.                                                                        | `threat-model.test.ts`; _(existing)_ `catalog-publish.test.ts`                                               |
| Process crash and shutdown                  | An expired claim recovers as `possibly_started` with its reservation settled `uncertain`; replaying the idempotency key joins the same claim, a changed payload is `IDEMPOTENCY_CONFLICT`; drain exits 0 with a recorded outcome. | `threat-model.test.ts`; _(existing)_ `gateway-boot.test.ts`, `invocation-ledger.test.ts`                     |
| Safe degraded mode                          | Classifier failures are never cached (healthy judge recomputes and succeeds); degradation never widens eligibility.                                                                                                               | `threat-model.test.ts`                                                                                       |
| Quotas/budgets across replicas              | Two independent pools reserve concurrently against one quota window: exactly the granted count succeeds and `used` equals it; duplicate claims across replicas share one claim id.                                                | `threat-model.test.ts`; _(existing)_ `budget-ledger.test.ts`, `invocation-ledger.test.ts`                    |

## Findings from T050

1. **Fixed — transport errors were mapped to 500.** Fastify body-limit and
   malformed-JSON errors carry `FST_*` codes; the error handler treated any
   `.code` as a Heimdall error code and returned 500. Oversized bodies now
   return 413 `CONTEXT_OVERFLOW` and malformed JSON returns 400
   `INVALID_REQUEST`, asserted in the threat suite.
2. **Known limitation — HTTP idempotency is per-process.** The HTTP invocation
   path uses the in-memory `idempotencyStore`; the durable claim store
   (`invocation.invocation_claims`, with lease recovery) is exercised at the
   module layer by the restart/replica drills. This blocks _multi-replica
   hosted invocation_ until the durable store is wired into the HTTP path;
   single-replica use and the route-only pilot are unaffected.
