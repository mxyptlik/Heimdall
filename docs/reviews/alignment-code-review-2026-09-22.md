# Heimdall alignment and code review

Review date: 2026-09-22. Reviewed HEAD: `a29a4e0143d5d21d3f3b0847081c4293e693648a`. The working tree was clean before review artifacts were added. No production source was changed in this review.

## Verdict

**Do not treat the current implementation as correct, complete, or ready for live paid inference.** It is a substantial foundational implementation with passing existing tests, but this review found reproducible violations of core routing, tool-selection, deadline and recovery requirements. Several affected tasks are marked DONE.

There are 26 task cards marked DONE out of 53 mandatory cards, 27 mandatory cards still TODO, and two optional TODO cards. This is a checklist count, not a percentage of product completion. The runtime has not reached an end-to-end gateway milestone: no composed routing service, HTTP invocation path, real completion provider, SDK client or DSH connector exists yet. M0 is also incomplete because the DSH feasibility spike T007 remains TODO.

The architecture broadly follows the requested modular monolith and separate SDK layout. Domain functions, contracts, fake providers, PostgreSQL adapters, caches and a Jev adapter exist. Real model profiles, measured model performance and executable held-out coding tasks are not populated. The catalog contains three synthetic profiles. Dataset candidates, a task schema and two example fixtures exist; train/tune/test contents remain unassigned.

This report distinguishes reproduced defects, source-established defects, unfinished planned work and verification limitations. A review cannot establish the absence of every possible bug; no such guarantee is made here.

## Checks actually performed

| Check                                             | Result                                                                         |
| ------------------------------------------------- | ------------------------------------------------------------------------------ |
| `pnpm.cmd test`                                   | Exit 0: 27 test files passed, 4 skipped; 243 tests passed, 26 skipped          |
| `pnpm.cmd typecheck`                              | Passed                                                                         |
| `pnpm.cmd --filter @heimdall/gateway typecheck`   | Passed, including gateway test TypeScript                                      |
| `pnpm.cmd boundaries`                             | Passed; scanned 40 source files, but checker has blind spots described below   |
| `pnpm.cmd lint`                                   | Passed; this command checks Prettier formatting, not semantic lint rules       |
| `pnpm.cmd --filter @heimdall/contracts gen:check` | Passed; generated contracts match schema                                       |
| `node docs/reviews/reproduce-review.mjs`          | Completed; recorded concrete defective behavior in `review-traces.json`        |
| Git state                                         | Read with command-scoped `safe.directory`; no global Git configuration changed |

The PostgreSQL suites were skipped because `TEST_DATABASE_URL` was not configured in this review environment. Historical database successes in `brain.md` were not counted as fresh verification. No credentials were read, no provider calls were made, no paid evaluation ran, and no deployment was attempted. Database findings below are source/SQL analysis unless explicitly labelled otherwise.

The keyless probes are in [reproduce-review.mjs](reproduce-review.mjs), with output in [review-traces.json](review-traces.json). Run `pnpm.cmd typecheck` first so probes import current compiled modules. The script reports observed behavior; its successful exit means the probes executed, not that the implementation passed correctness assertions. Initial tool probes included an invalid extra `name` field; that fixture was corrected before the saved traces and findings were finalized.

## Priority definitions

- **P1:** fix before composing or enabling the live gateway; breaks a core correctness, policy, budget or recovery invariant.
- **P2:** fix before declaring the associated module complete or starting a production pilot; reliability, maintainability or evidence-integrity defect.
- **P3:** documentation and progress-record cleanup.

No P0 incident was established: there is no evidence of a deployed system currently causing production harm.

## P1 findings, in recommended repair order

### F01 — Required quality floors and risk/first-token gates are not enforced

**Locations:** `apps/gateway/src/modules/selection/domain/eligibility.ts:162`; `apps/gateway/src/modules/selection/domain/ranking.ts:191`.

Eligibility checks that a quality lower bound exists. Ranking calls a candidate “certified” if that field is merely present. Neither consumes the configured maximum regression against baseline. The ranking interface cannot express the baseline measurement needed for this comparison. Risk minimum and optional time-to-first-token policy are likewise not enforced by the current selection modules, despite comments assigning risk to ranking.

**Trace:** R05 passes a candidate with quality lower bound `0.01`, a configured quality reference and `maxRegression=0.05`; it is eligible and selected. No baseline comparison is possible. The increased-risk golden test only asserts that routing succeeds; it does not establish a stronger risk floor.

**Impact:** cheap, poorly performing candidates can pass the central quality-before-cost promise. A strict first-token limit can be ignored.

**Repair:** make workload-scoped baseline evidence and effective quality/risk/latency floors explicit inputs; reject or use only an eligible baseline on missing evidence; apply the same certification to every fallback and pin. Test cheap-but-below-floor, unknown baseline, elevated risk and first-token violations. Reopen T010/T015/T019.

### F02 — Provider errors after committed output trigger retries/fallback

**Location:** `apps/gateway/src/modules/invocation/application/coordinator.ts:520`.

The `terminalError` branch returns `kind: 'failed'` without checking `committed`. `runAttempts` then retries or `invokeRoute` advances to the next model. The earlier text/tool prefix is discarded from the final returned result.

**Trace:** R01 emits text then an error from A. Heimdall invokes B, returns `completed` for B, and returns no original text. This violates the coordinator's own commitment semantics. No user-facing stream exists yet, but wiring one onto this state machine would inherit the error.

**Repair:** committed errors must return an interruption with the delivered prefix and original attribution; no retry or fallback. Test text and tool fragments followed by retryable and nonretryable errors in both recovery modes. Reopen T030.

### F03 — Deadline and cancellation do not bound provider work

**Locations:** `coordinator.ts:151`, `coordinator.ts:471`, `coordinator.ts:497`.

No deadline timer aborts the provider controller. Deadline checks run only before attempts and after the next event arrives. A stalled `invoke()` or iterator can hang past the deadline. A pre-aborted caller still passes reservation and dispatch. Returning early does not necessarily cancel provider work.

**Traces:** R02 used a 10 ms deadline; provider signal was still un-aborted after 80 ms and the result arrived roughly 82 ms after start. R04 dispatched a provider despite an already-aborted caller signal.

**Repair:** combine caller cancellation with an active total-deadline signal, guard dispatch, bound pending invoke/iteration waits, clean up timers/listeners and close/cancel the transport. Keep possibly-started spend uncertain. Test stalls before headers and between chunks, not only fake-clock checks between synchronous events. Reopen T030.

### F04 — Iterator exceptions bypass the typed result and budget settlement

**Location:** `coordinator.ts:497`.

Only `provider.invoke()` has a catch. An exception from `response.events` rejects `invokeRoute` outright, bypassing interruption/fallback logic and the returned ledger.

**Trace:** R03 yields a text prefix then throws `socket reset`; the raw exception escapes.

**Repair:** handle iterator and cleanup failures; preserve commitment, prefix and execution certainty, and reconcile exactly once. Test pre-commit and post-commit exceptions. Reopen T030.

### F05 — Output limits used for admission are not sent to the provider

**Location:** `coordinator.ts:471`; `CompletionRequest.maxOutputTokens` is declared at line 37.

Dispatch forwards candidate/model/messages/tools but omits `maxOutputTokens`. The admitted output-token requirement therefore does not constrain actual generation. Structured-output requirements are also absent from the completion request port, even though eligibility accepts `request.outputSchema`.

**Trace:** R01's captured provider calls show `maxOutputTokens: null` although the coordinator admitted 100 required output tokens.

**Repair:** explicitly distinguish requested output, reserved maximum and provider-enforced maximum; bind and forward the enforceable limit and requested output format. Reject strict budget guarantees for unbounded charge categories. Add captured-request assertions. Reopen T006/T030 before T031.

### F06 — “Durable budget ledger” is not an atomic budget admission implementation

**Locations:** `apps/gateway/src/modules/invocation/adapters/postgres.ts:155`, `:165`, `:178`; `apps/gateway/migrations/0001_init.sql:145`.

`reserveBudget` blindly inserts an amount. It has no cap comparison, budget-scope lock, claim/attempt link or transaction joining reservation to dispatch ownership. Expired-claim recovery only changes claim status, despite its comment saying reservations become uncertain. Reservations cannot be located by claim because the schema does not link them. The coordinator uses a caller-supplied in-memory ledger and never calls this store.

**Impact:** atomic idempotency-key insertion does not prove cross-request monetary admission. Independent replicas can admit against stale totals; restart recovery cannot reconstruct the claimed ownership-to-budget relationship. This is a missing acceptance requirement in a DONE task, not just future HTTP wiring.

**Repair:** define the durable budget scope and implement transactional compare/reserve/claim with fenced ownership and claim/attempt foreign keys. Recover reservations with their claim, test concurrent budget exhaustion and crash windows using real PostgreSQL. Reopen T023; integrate it into T030/T034.

### F07 — Quota initialization is not idempotent

**Locations:** `apps/gateway/src/modules/access/adapters/postgres.ts:181`, `:200`; `apps/gateway/migrations/0001_init.sql:32`.

`ensureQuotaWindow` uses `ON CONFLICT DO NOTHING`, but no unique constraint covers `(tenant_id, window_start, window_end)`. Repeated initialization creates duplicate rows. `reserveQuota` updates all matching rows, then returns success only when exactly one row was updated.

**Source trace:** initialize the same window twice → two distinct identity IDs → reserve updates both rows → `rowCount=2` → returns false after consuming quota. No later migration supplies the missing uniqueness constraint.

**Repair:** add a uniqueness migration with an explicit existing-duplicate reconciliation strategy; make initialization and reservation transactional/idempotent. Test concurrent initialization and exact quota accounting. Reopen T022. SQL finding; not rerun against a database here.

### F08 — Ranking can replace a model that continuity explicitly retained

**Location:** `apps/gateway/src/modules/selection/domain/ranking.ts:279`.

`retentionHolds=true` still permits a cheaper challenger when savings exceed a threshold. Accepted C5 permits a mid-task downgrade during **caller-requested reevaluation**; continuing work must retain the eligible model. The ranking interface receives no explicit reevaluation authorization and reverses a retention decision anyway.

**Trace:** R06 retains A with cost 10, offers B with cost 1, and receives B as primary even though retention holds.

**Repair:** make retain versus select an explicit controlling decision. Apply switching economics only on authorized reselection; pins must not be overridden by retention postprocessing. Add an integration test connecting continuity to ranking with unequal costs. Reopen T015/T019; preserve T013's intended reducer behavior.

### F09 — Successful but uncertain continuity judgments become definite task changes

**Location:** `apps/gateway/src/modules/understanding/application/understanding.ts:318`.

Every successfully mapped result sets `uncertain: false`; continuity uses a hard 0.5 split. Uncertainty only appears on failure/degradation. A nearly balanced valid judgment can therefore trigger reselection, violating “uncertain means retain.”

**Trace:** R11-R12 supplies continuity probability `0.49`; output is `continues:false, uncertain:false`.

**Repair:** retain probability/uncertainty information through the feature port, define a configurable conservative uncertainty policy, and calibrate it in T042. Test near-boundary successful responses through T013. Reopen T026; calibration being deferred does not justify deleting uncertainty now.

### F10 — Empty classifier endpoint metadata bypasses egress checks

**Location:** `understanding.ts:175`.

Both endpoint allow checks use `every`. Empty lists satisfy them, even though an empty endpoint description establishes no authorized provider or region.

**Trace:** R11-R12 uses empty endpoint lists and still invokes the semantic judge.

**Repair:** require a nonempty verified actual endpoint identity and region coverage, bound to the configured adapter; unknown metadata must degrade or deny. Test empty, partially unknown and mismatched endpoint configurations. Reopen T026 before sending real customer context.

### F11 — Policy overrides can silently remove first-token limits

**Location:** `apps/gateway/src/modules/access/domain/policy.ts:125`.

The resolver replaces the entire latency object. An override containing a tighter p99 but omitting first-token latency removes the inherited limit. Conversely, introducing a first-token limit when the parent has none is rejected as widening.

**Trace:** R07 starts with p99 30000 ms and first-token 100 ms; overriding p99 to 20000 yields `{maxP99Ms:20000}` with the 100 ms constraint lost.

**Repair:** merge optional fields restrictively, preserving unspecified parent bounds. Test omission and introduction separately. Reopen T004.

### F12 — Tool bundles duplicate definitions and may be split

**Location:** `apps/gateway/src/modules/tool-selection/domain/select.ts:106`.

Each wanted tool is pushed unconditionally even if bundle expansion already inserted it. Budget admission is then per individual tool instead of per bundle.

**Traces:** R08 selects `[tool_a, tool_b, tool_b]` from a two-tool bundle. R08-partial returns only `tool_a` when the whole bundle does not fit. Duplicate definitions inflate token accounting and may fail provider validation; partial bundles violate the declared dependency group.

**Repair:** construct deduplicated groups, admit bundles atomically, define essential-bundle overflow, and generate omission traces only from the final set. Ensure compatibility repair in `compose.ts` preserves bundles too. Reopen T014/T016.

### F13 — The shortlist silently drops essential tools

**Location:** `select.ts:91`.

Essentials sort first but the 200-tool slice happens before essential completeness validation. More than 200 essentials silently lose members and selection succeeds.

**Trace:** R09 provides 201 valid essential tools with sufficient token budget; success contains 200 and one `shortlist_bound` omission.

**Repair:** explicitly fail when essentials exceed the supported bound, or process them through a bounded mechanism that retains all. Test essential counts around 200 and compound bundles. Reopen T014.

## P2 findings

### F14 — The coordinator buffers the entire stream and accepts invalid terminal sequences

**Locations:** `coordinator.ts:493`, `:502`, `:504`.

The only output API is `Promise<CoordinatorResult>` containing an accumulated array. No incremental consumer receives text before provider completion, so the implementation cannot currently provide streaming latency or backpressure. Stream validation accepts multiple finish events and content after finish.

**Trace:** R14 returns `completed` with `[finish, finish, text]`. Late usage is legitimate, but a second terminal or late text is not.

**Repair:** expose an incremental sink/async stream with bounded buffering; enforce sequence, attempt attribution and terminal grammar, permitting only explicitly allowed late usage. Reopen T030; T034 being TODO explains absence of SSE but does not supply a streaming coordinator interface.

### F15 — Over-budget primary blocks an affordable eligible fallback

**Location:** `coordinator.ts:351`.

Admission failure is always fatal, even if the next ranked candidate fits remaining funds.

**Trace:** R15 has budget 10, primary bound 11, next bound 1; result is `BUDGET_EXCEEDED` and the cheaper provider is never called.

**Repair:** distinguish exhausted budget from candidate-specific unaffordability; continue scanning eligible affordable candidates when fallback is allowed. Test strict pin and caller-coordinated modes. T030.

### F16 — Known usage above reservation is discarded into a smaller uncertain amount

**Locations:** `coordinator.ts:616` (`settleWithUsage`); `apps/gateway/src/modules/invocation/domain/budget.ts` (`reconcileReservation`).

The domain rejects confirmed spend above the held amount. The coordinator then converts only the original bound to uncertain spend, dropping the larger known provider charge from its returned accounting. `diagnoseOverrun` cannot detect the lost amount.

**Repair:** preserve actual observed spend even when it exceeds the cap, mark an overrun explicitly, block subsequent dispatch and retain the offending measurement. Admission and truthful settlement must be separate concerns. Add a bound-1/actual-2 test. T012/T030. Source-established, not a live billing experiment.

### F17 — Monetary ranking compares different currencies numerically

**Location:** `ranking.ts:92`.

The normal comparator compares nanos without currency validation. Compound tie-break handling does check currency, but normal selection does not.

**Trace:** R16 ranks EUR 1 against USD 2 without any exchange-rate input.

**Repair:** constrain a ranking pool to the budget currency or use a versioned explicit conversion policy. Reject incomparable values rather than claiming cheapest. T015.

### F18 — Cache size limits are not actual bounds

**Location:** `apps/gateway/src/platform/cache.ts:66`.

After evicting all entries, `set` still inserts an entry larger than `maxBytes`. Zero/invalid limits are not rejected. `sizeOf` counts string characters, not encoded bytes, and omits keys.

**Trace:** R10 configures 10 bytes, inserts 100 characters, and reports 102 bytes stored with one entry.

**Repair:** reject oversized entries, validate limits and use a defensible byte-accounting policy. Bound single-flight concurrency as well as completed entries. Test oversized and Unicode values, keys, and zero capacities. Reopen T024.

### F19 — Feature-cache identity and cancellation do not match semantic execution

**Locations:** `understanding.ts:240`, `:248`, `:255`; `understanding/application/cache.ts:49`.

The input digest omits `toolSelection.enabled`, though projection depends on it. Keys omit semantic model/engine version despite a replaceable judge. The understanding service does not forward a waiter signal to the cache, and its shared loader closes over the first caller's signal/deadline. Cancelling the first caller can abort semantic work needed by others; later waiters do not independently detach through this service.

**Trace:** R17 calls disabled selection and then enabled selection with the same catalog: only one judge call occurs and the second result is a cache hit despite changed projected state.

**Repair:** key the exact projected state plus all interpretation/configuration versions; separate shared-work lifetime from waiter lifetime and enforce each request deadline. Also retain Jev model/usage metadata rather than dropping it from `JudgeOutcome`, so classifier cost can be audited downstream. T024/T026.

### F20 — Normal catalog updates are quarantined with no promotion path

**Locations:** `apps/gateway/src/modules/catalog/application/publish.ts:196`; `catalog/domain/profiles.ts:94`.

Publication treats any changed price/capability/evidence-kind against the active revision as a conflict. There is no reviewed-resolution input allowing a verified newer revision to supersede it. Quarantine is appropriate for unresolved contradictory evidence, but not a terminal state for every legitimate update.

**Trace:** R13 changes the revision, effective date and price; publication returns `POLICY_DENIED` rather than providing a reviewed update path.

**Repair:** distinguish conflicting observations from approved effective revisions; add explicit resolution/promotion evidence. Stage writes should also be transactional and reject same-revision/different-payload collisions: currently `ON CONFLICT DO NOTHING` can leave the old profile while appending new evidence/prices. `stagedRecords()` returns every revision, which cannot directly pass upload uniqueness once a candidate has multiple revisions. T021/T032.

### F21 — Fresh evidence for one field keeps unrelated stale facts eligible

**Locations:** `eligibility.ts:156`; `catalog/application/publish.ts` (`snapshotBlockedCandidates`).

Any evidence record without expiry, or with a future expiry, makes the whole profile appear live. This does not bind hard capability, price, quality and latency facts to their individual evidence. An unrelated permanent vendor record can mask expired capability or evaluation evidence.

**Repair:** carry field/workload-scoped provenance and validity into resolved candidate facts; enforce freshness for every fact used in admission. Test mixed fresh/stale evidence rather than only all-expired profiles. T003/T010/T021.

### F22 — Module boundary checks miss ordinary relative deep imports

**Location:** `scripts/check-boundaries.mjs:163` (cross-module import loop).

The checker looks for the literal `modules/<name>/` in import strings. An ordinary cross-module import such as `../../catalog/domain/profiles.js` lacks that substring and is not rejected. SDK relative traversal such as `../../../apps/gateway/...` similarly bypasses the package-prefix checks. The design's allowed dependency direction matrix is not enforced either.

**Repair:** resolve imports to canonical file/module ownership and validate edges, ideally using TypeScript's parser/resolver. Add committed negative fixtures for relative imports, aliases, dynamic imports and SDK traversal. The current green check does not prove the modular-monolith boundary contract. T001.

### F23 — Authentication scans every active API key

**Location:** `apps/gateway/src/modules/access/adapters/postgres.ts:69`.

Every verification selects every nonrevoked key across tenants and loops in process, despite `key_hash` being indexed as the primary key. Invalid unauthenticated traffic scales database transfer and CPU with total installed keys.

**Repair:** compute the presented digest and perform an indexed exact lookup; retain appropriate comparison and rate limiting. Test revoked/unknown keys and large-key-count behavior. T022/T046.

### F24 — Claimed durable ownership, tenant isolation and immutable evidence need stronger enforcement

**Locations:** `invocation/adapters/postgres.ts:110`, `:135`, `:155`; `0001_init.sql:185`.

Post-claim methods accept a bare claim/attempt/reservation ID without tenant or lease-owner fencing. `recordAttempt` checks uniqueness, not whether the caller owns a live claim. A stale owner can insert an unused ordinal after recovery. Status updates accept arbitrary strings. Database grants allow UPDATE of all ledger/evidence tables, including records described as append-only. This is not a demonstrated external exploit because HTTP is absent, but it is an unsafe store boundary for the hosted integration.

**Repair:** require scoped identities and valid state transitions, use conditional writes/fencing tokens, and limit updates to mutable records. Preserve append-only usage evidence. Add wrong-tenant, stale-owner, expired-lease and tampered-transition tests with the actual runtime role. T020/T023/T050.

### F25 — CI and acceptance records overstate coverage

**Locations:** `.github/workflows/ci.yml`; `package.json`; `apps/gateway/test/golden-route.test.ts:319`; `evaluation/manifests/splits.v1.json`.

CI runs root typecheck and tests, but not package test typechecks, contract-generation verification or formatting. Root `ci` does not even run tests. The database test titled “dispatches at most one provider attempt” proves unique row insertion, not dispatch/crash integration. The risk golden test does not assert risk-dependent eligibility. The dataset registry says `sealed:true` while all evaluation partitions are `unassigned`; this is a sealed policy proposal, not a frozen task corpus.

**Repair:** define one required verification command; make CI run it against a disposable database and compiled-from-clean packages. Strengthen assertions to cover the found behaviors. Separate dataset-plan sealing from content hashes/instance manifests. Do not convert historical green checks into evidence for untested invariants. T001/T009/T019/T023.

## P3 — Progress documentation is internally inconsistent

`docs/implementation-plan.md:3` still says no runtime tasks are complete, while 26 task cards are DONE. `brain.md` lists T020 as DONE but retains an old “T020 stays READY” environment note. Its current application summary says no transport, while a real Jev HTTP adapter exists; clarify that completion-provider/gateway transport is absent. Historical statements in the ledger should remain historical, but current checkpoint claims should be reconciled.

Do not simply flip every DONE card back to TODO or erase past evidence. Add reopening records with the finding IDs, affected acceptance criteria and remediation evidence required. This report leaves status changes to the repair pass so the audit baseline stays visible.

## Empty code, unfinished work and legitimate deferrals

| Area                        | Observed state                                                   | Assessment / next tasks                                          |
| --------------------------- | ---------------------------------------------------------------- | ---------------------------------------------------------------- |
| Gateway entrypoint          | `apps/gateway/src/main.ts:16` prints scaffold text; no server    | Expected unfinished T027/T029/T034; not a functioning gateway    |
| Routing module              | `modules/routing/public.ts` exports only a constant              | T027/T028 TODO                                                   |
| Feedback module             | `modules/feedback/public.ts` exports only a constant             | T033 TODO                                                        |
| TypeScript SDK              | `sdk/typescript/src/index.ts` exposes version constants          | T035 TODO; no client methods                                     |
| DSH connector               | No connector implementation files in integration folder          | T007 and T037–T040 TODO; main integration risk unresolved        |
| Completion providers        | Fake/provider-neutral port only; no OpenRouter adapter           | T031 TODO                                                        |
| Real profiles               | Synthetic fixture JSON only                                      | T032 TODO; no production model data                              |
| Evaluation                  | Candidate/license manifest, draft rubric/schema and two examples | T041–T045 TODO; no measured quality/cost/latency records         |
| Compatibility / Python      | Not implemented                                                  | T036/T048 TODO                                                   |
| Operations and release      | Deployment, load tests, security verification and pilots absent  | T046–T053 TODO                                                   |
| Optional caches/exploration | Not implemented                                                  | Correctly optional T054/T055; do not prioritize over correctness |

Remaining mandatory IDs: **T007, T027, T028, T029, T031–T053**. Existing TODO markers and scaffold constants are not concealed implementations. Ordinary `return undefined` branches in arithmetic/validation functions represent failure/unknown results; they are not automatically empty functions.

Correctly preserved exclusions include formal task IDs, compound-task decomposition, goal definition, complexity prediction, parallel hedging and Heimdall tool execution. No implementation of those excluded subsystems was found. Sequential provider fallback is legitimate V1 behavior, distinct from deferred task rerouting and parallel hedging.

## Recommended execution sequence

1. **Repair policy and routing invariants:** F01, F08–F13; add failing regression tests first, then prove the corrected behavior through composed domain scenarios.
2. **Repair invocation correctness before paid providers:** F02–F06 and F14–F16. Establish a genuinely incremental, cancelable, durably accounted attempt API before T031/T034 build against it.
3. **Repair persistence and cache correctness:** F07, F18–F21, F24. Run concurrent PostgreSQL tests using a disposable cluster and runtime-role credentials, not only superuser grants inspection.
4. **Strengthen guardrails and evidence:** F17, F22, F23, F25 and the progress-record cleanup. Reconcile affected DONE tasks against acceptance evidence.
5. **Complete T007, then compose the product:** T027/T028/T029, T031/T034, T035/T036, T037–T040. Keep provider and SDK retries coordinated.
6. **Populate and evaluate real profiles:** T032 and T041–T045, followed by portability, operations and controlled pilot/release tasks. Do not claim savings or a quality floor from synthetic fixtures.

No product clarification is required to start these repairs. To freshly verify the PostgreSQL behavior, provide/configure a disposable `TEST_DATABASE_URL` with the privileges needed by the existing per-file test-database setup. No production database should be used: the test helper drops/recreates its named test databases. Live provider credentials, spend limits and actual evaluation candidates remain later gates.

## Review limits

This pass inspected the project contracts, selection/tool/continuity logic, invocation coordinator and stores, policy/authentication, catalog publication, caches, Jev adapter, test setup, migrations, boundary checker and progress records. It did not audit every upstream DSH dependency, run a vulnerability database scan, measure live provider protocols, render a UI, benchmark performance, verify external dataset licenses anew, or execute the skipped PostgreSQL suites. Database races and hosted tenant behavior require the targeted follow-up tests described above. The report is a prioritized set of evidenced findings, not a proof that all remaining defects have been discovered.
