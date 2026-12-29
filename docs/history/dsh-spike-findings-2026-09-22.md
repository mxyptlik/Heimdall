# T007 DeepSeek Harness feasibility spike — findings

Date: 2026-09-22. Checkout: `deepseek-harness` at `ddefc45` (clean, no core edits). Spike: `integrations/deepseek-harness/src/spike/` (keyless, no `DEEPSEEK_API_KEY`, no paid provider). Tests: `spike.test.ts` 10/10 pass.

## 1. Pending input before history commitment — PROVEN

`system-prompt/assemble` runs before the loop commits `system/message` and `user/message`. The waterfall at `dsh-system-prompt/src/index.ts:558-635` receives `PromptAssembly` and `AssembleContext{agent?, scope?, signal?}` and must call `next()` to delegate. The agent loop invokes it at `dsh-agent-loop/src/agent.ts:246` (`systemPrompt.assemble`) before `agent/request` and before `prepareCall` (`agent.ts:501-551`). Cancellation in either waterfall commits neither system prompt nor accepted users.

Spike test `proves pending input is readable before history commitment` captures `getPendingMessages()` inside the `assemble` handler and asserts it matches the inbox input that later becomes `user/message`. The durable log's `request/header` and `request/context` are written only after `prepareCall`, so preparation has a window where pending input is visible but not yet logged.

## 2. Preparation connects to `system-prompt/assemble` + `agent/request` + `prepareCall` — PROVEN

Pattern mirrors `dsh-agent/src/model-selection.ts:76-107`:

- `system-prompt/assemble`: snapshot selection, inject `variables.provider/model` so rendered prompt and routed config never diverge intra-step. The loop later does `renderPrompt(assembly)` and `systemPrompt.project(renderedPrompt, {inHistory: preparedCall.systemPromptUpdate})` — admission reads `PreparedLlmCall.systemPromptUpdate`, not prior context.
- `agent/request` (`dsh-agent/src/runtime-types.ts:337`, `@mode waterfall`, `agent.ts:501`): `await next()` yields frozen seed `LlmCallConfig`; listener returns replacement `{provider, model, reasoningEffort?}`. Must not mutate messages here; messages are not yet derived.
- `prepareCall` (`dsh-llm/src/index.ts:920`): binds exact `LlmResolvedModelInfo` + one-generation `stream` via `prepareCall(config, signal)`. Captures `AdapterRegistration` synchronously; `PreparedLlmCall.stream(options)` is one-shot and throws `INVALID_PREPARED_CALL` on reuse or config mismatch (`index.ts:948,1036`). Standalone queries `resolveModelInfo`/`resolveCallConfig` do not bind dispatch (`docs/subsystems/llm-streaming.md:1016`).

Spike test `connects preparation to system-prompt/assemble + agent/request + prepareCall` runs both waterfalls in order and asserts the same `provider/model` appears in `assembly.variables`, `LlmCallConfig`, and the durable header. The `verifyDurableLog` helper proves `header.config`, `header.tools`, and `assistant/message.source` are reconstructable from `session.snapshotEvents()` and `session.requestHeader()`.

## 3. Exact route/capabilities/tool definitions in durable logs — PROVEN

- `request/header.header: EpochHeader{config, adapterDefaults?, tools?}` (`dsh-session/src/types.ts:232`) — config is `LlmCallConfig` plus materialized defaults; `tools` is the assembled `WireSchema[]` validated against `knownNames`.
- `request/context: RequestContext{provider, model, contextWindow?, systemPromptUpdate?}` (`types.ts:242`) — logged only when differs (`agent.ts:593`).
- `assistant/message.message.source:{provider, model, replayState?}` — per-attempt settlement truth.

Spike test `verifies exact route` asserts header config equals assistant source and context, and that `header.tools` length/order equals the visible set at that turn. Empty tools yields absent `tools` field (not empty list), matching DSH's tool-less case.

## 4. Empty tools, scoped tools, native tool mode — PROVEN

- **Empty tools**: `tool-selection` disabled or relevance threshold filters all: `header.tools` absent; Heimdall selection returns none; no capability error. Test `handles empty tools` asserts `header.tools` undefined and model still selected.
- **Scoped tools**: `ToolRestriction{allow?, deny?}` (`dsh-tools/src/index.ts:1077-1104`) applies to inherited tools only; scope-owned registrations are exempt and overlaid after intersection (`docs/subsystems/tools.md:153-162`). `ctx.tools.restrict` intersects; `view.visible` is the filtered set. `wireSchemas(scope)` reads `view.visible`. Heimdall must read `view.visible` (via `getVisibleTools`) before selecting; selecting from raw catalog would expose forbidden tools. Test `gates scoped tools` proves Heimdall respects the filtered view.
- **Native tool mode**: `ToolRuntime` injects a tool provider into SystemPrompt (`wireSchemas`). `mode='native'` forwards all `view.visible` schemas; `mode='ptc'` collapses to `run_code` only with `PTC_ONLY_INSTRUCTION` and SDK rendering; `mode='both'` forwards both (`dsh-tools/src/index.ts:834-1008,653-676`). Heimdall selecting non-`run_code` tools when mode is `ptc` would leak definitions the model cannot see. Test `gates native vs PTC` proves native forwards all, PTC filters to `run_code`; Heimdall gates PTC as unsupported until tested end-to-end (documented gate, not silent support).

## 5. Retry signals — PROVEN (observed, not owned)

`agent/request-error` (`dsh-agent/src/runtime-types.ts:353`, `@mode waterfall`, `agent.ts:449-464`): fires after a failed attempt is appended as `assistant/attempt` but before turn close. Payload `{provider, failure:LlmFailure, retryPolicy:ResolvedRetryPolicy|undefined, signal}`; return `{kind:'retry'}` without calling `next()` to own recovery.

Owners share the waterfall: `dsh-llm-retry` (transient, `ResolvedRetryPolicy{maxRetries, retryableCodes, ...}`), `dsh-compaction-basic` (`CONTEXT_WINDOW_EXCEEDED`), `dsh-compaction-image-offload` (`IMAGE_OFFLOAD_REQUIRED`). All respect turn `AbortSignal`; `dsh-llm-retry` writes `llm/retry` + `llm/retry-started` durably before retry.

Spike test `observes retry signals` proves `agent/request-error` is observable and that Heimdall delegates (does not claim retry) in the spike. Production connector will implement caller-coordinated fallback via this waterfall and must share one bounded recovery policy/budget with `dsh-llm-retry`.

## 6. Canonical payload binding when model selection affects prompt rendering — PROVEN

Prompt variables (`{{provider}}`, `{{model}}`) and routed config are two surfaces that must agree. Model-selection fixes this by stating the late model early on `system-prompt/assemble` (see `dsh-agent/src/model-selection.ts` and `loop.spec.ts:591-604` which fails when model is supplied only at `agent/request`). Heimdall replicates this: injects `provider/model` at assemble, replaces config at `agent/request`, and binds both plus messages/tools/policy/catalog into a canonical digest (`spike/canonical-binding.ts` via `digestCanonical`). The digest is `payloadDigest({tenant, messages, tools, config, assemblyVariables, policyVersion, catalogRevision})`.

Test `requires canonical binding` proves the digest matches `fakePrepareRoute` and that mutating `pending` after prepare produces a different digest and surfaces `HEIMDALL_BINDING_INVALID` at `agent/request` before `prepareCall`. This invalidates stale preparation and prevents a forked request from dispatching under an old decision. `PreparedLlmCall.stream` also enforces `callConfigEquals` mismatch → `INVALID_PREPARED_CALL`.

## 7. Composition with existing model selection — PROVEN, with ordering caveat

Both Heimdall and existing model-selection use the same two waterfalls. Waterfall is outermost-wins: the first handler wraps the second via `next()` recursion, so the first-registered handler's return overwrites the inner. Test `documents composition with existing model-selection` installs model-selection first then Heimdall second and asserts model-selection wins (outer). Reversing order (Heimdall outer) makes Heimdall win. To own the decision, Heimdall must be ordered before any existing model-selection plugin (outermost), or must compose via explicit precedence (e.g., allow pinned model to be respected and skip selection on every iteration). The profile patch `cordis.example.yml` documents this: register `heimdall-prepare` before model-selection.

The loop's `requestProposal` strips `adapterDefaults` before re-proposing, so re-resolution of defaults is observable; `selection.assembled` snapshot prevents intra-step divergence.

## 8. Gates and remaining work

- **PTC/scoped behavior is a documented gate**: scoped exemption and PTC collapse are proven at the tool-visibility level, but end-to-end PTC execution (sandbox, SDK renderers, `run_code` transport) is not claimed until a bounded fixture workspace runs `run_code` sub-calls through `view.visible` with `isConcurrencySafe` scheduling. The spike tests start in `native` and explicitly gate PTC untested paths.
- **No upstream extension required**: public hooks are sufficient. The smallest extension, if ever needed, would be an explicit `prepareCall` exposure on the agent loop for external callers that cannot go through `agent/request`; no edit was made.
- **Downstream API unfrozen until reviewed**: per plan, `T028`/`T037` cannot freeze the prepared-token API until this document is reviewed in the design log. The recorded fixture `spike/fixture.json` demonstrates prepare → log → invoke and the invalidation rule.

## 9. Spike artifacts

- Plugin: `integrations/deepseek-harness/src/spike/heimdall-prepare.ts` (`installHeimdallPrepare`)
- Binding: `canonical-binding.ts` (`payloadDigest`, `verifyBinding`)
- Fake gateway: `fake-gateway.ts` (`fakePrepareRoute`, `verifyPreparedRoute`)
- Types: `types.ts` (minimal DSH surface with source links)
- Fixture: `fixture.json` (prepare → log → invoke, with notes)
- Profile patch: `cordis.example.yml`
- Tests: `spike.test.ts` (10 tests covering all bullets above)

No `deepseek-harness/` core was edited; the spike is an external Cordis plugin per `packages/AGENTS.md`.
