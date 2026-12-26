# Heimdall test-library review

Reviewed all 217 cases against the Python API, configuration, migrations and web console. **I found 32 missing cases**, including several concerning billing and workspace isolation.

The biggest gap is overlapping operations that individually have coverage but can interact incorrectly when their results arrive in a different order.

This was a static, read-only review. No files changed, tests run, network used or `.env` files opened. The findings below distinguish missing tests from confirmed implementation differences.

## 1. Missing cases

Ordered by severity. Suggested numbering continues from TL-217. Each case uses the library's stand-in setup unless otherwise stated.

### Critical — money, isolation and authorization

| ID | Setup | Steps | Expected result | Why it matters |
|---|---|---|---|---|
| 218 | Two `call` keys belonging to different developers in W1 | K1 completes a request. K2 repeats its exact body and idempotency key. | K2 cannot retrieve K1's private answer through replay. | **Likely isolation defect.** Replay is scoped to workspace, not API key. |
| 219 | Two users sharing a key, same idempotency value | Release 50 identical first requests simultaneously across workers. | One provider execution and charge. Others replay or receive `REQUEST_IN_PROGRESS`. | TL-012 starts with an already-running request. Simultaneous creation exercises a different race. |
| 220 | Idempotent request with uncertain provider billing | Lose the response after provider acceptance, restart, retry the same key. | `409 OUTCOME_UNKNOWN`, no second execution, `x-should-retry: false`. | Prevents duplicate payment after ambiguous failure. |
| 221 | Own-key spending enabled, two paid connections, separate API keys | Leave room for one hold under the shared own-key limit. Submit concurrently through different connections. | One admission, one refusal. Correct own-key totals and unchanged operator balance. | TL-087 covers the ordinary cap, not the separate payer accounting. |
| 222 | Two exhausted plans with automatic paid fallback | Make both plans fail simultaneously, with money for one paid fallback. | Only one paid fallback proceeds. Released plan attempts leave no duplicate holds. | Initial plan admission bypasses money limits. Fallback must enforce them again. |
| 223 | Daily key limit, one held call crossing midnight UTC | Start before midnight, settle afterwards, submit another request immediately after midnight. | Outstanding hold remains effective. Settlement counts in the period where the call ends, exactly once. | A period reset must not create free spending capacity. |
| 224 | Unknown cost charged yesterday, daily limit reset today | Spend against today's limit. Deliver yesterday's corrected cost afterwards. | Workspace total corrected once. Today's key allowance remains unchanged. | Late corrections can corrupt the new spending period. |
| 225 | Two workers, one unknown OpenRouter or Vercel charge | Make both reconciliation workers obtain the same successful lookup concurrently. | Exactly one balance adjustment, including key and own-key totals. | Duplicate reconciliation could refund or charge twice. |
| 226 | Two developers in W1 with separate keys | Each lists, edits, replaces and revokes the other's key. Use known IDs directly. | Neither can manage the other's key. Own keys remain manageable. Owner/admin retain authorized access. | The general role matrix does not distinguish two people with the same role. |
| 227 | Developer creating or replacing a key | Race the operation against removal from W1, repeating both commit orders. | No usable credential survives removal. Successful issuance before removal is subsequently revoked. | TL-122 only covers keys that already exist. |
| 228 | Two workers, a slow task reader | Pause, revoke or expire the calling key after admission but before generation reservation. | No subsequent generation is sent under the invalid key. Reader charges remain correctly accounted. | Authentication precedes several potentially slow operations. |
| 229 | Two workspaces with separate connections to the same provider and model | Have W1 receive a model refusal or quota exhaustion while W2 continues successfully. | W2's model availability, plan and connection remain unaffected across workers. | Ordinary successful isolation traffic does not exercise negative caches. |
| 230 | Restricted API key and a broader key in W1 | Establish a sticky conversation with the broad key. Continue using the same explicit session name with the restricted key. | Sticky state never bypasses the second key's model, connection or privacy restrictions. | Conversation memory is shared at workspace scope. |

### High — concurrent changes, failover and streaming

| ID | Setup | Steps | Expected result | Why it matters |
|---|---|---|---|---|
| 231 | Two clients sharing one API key and the **same** conversation | Start overlapping turns that choose different models, tasks and connections. Finish the newer request first. | Older completion cannot overwrite newer committed routing state. Check the next turn and task log. | Exercises session tickets in migrations 0026–0028. TL-132 uses different conversations. |
| 232 | Two overlapping turns in one conversation | Let the older turn succeed while the newer pending turn fails or is cancelled. Repeat with a crash. | Previous valid committed state survives. No failed choice becomes sticky and no pending writer remains. | Rollback and successful completion can race. |
| 233 | Key replaced with a grace period | Use old and new secrets simultaneously against one remaining spending allowance and running slot. Replace again before grace expires. | Both secrets share one key identity and limits. Only the current and permitted immediately previous secret work. | Rotation must not multiply available spending or access. |
| 234 | Outstanding invitations for one email in two workspaces | Complete two independent sign-ins simultaneously, then repeat after cancelling one invitation. | One account, correct memberships and roles, no cancelled invitation accepted after cancellation commits. | Invitation consumption and concurrent account creation interact. |
| 235 | Existing member with a pending invitation for a different role | Sign in again, then repeat after the invitation expires at seven days. | Invitation cannot overwrite existing membership. Expired invitation grants nothing. | Prevents unexpected privilege changes. |
| 236 | Slow provider that will certainly refuse, with eligible backups | While waiting, block the backup, narrow the key or enable no-training. Release the refusal. | Every subsequent attempt obeys current restrictions. No request goes to a newly forbidden destination. | TL-137/138 check new requests, not later attempts of an existing request. |
| 237 | Connection used by a delayed model-list or plan refresh | Delete the connection, recreate the same provider with a different credential, then release the old refresh. | No resurrected rows, old offers or quota state attached to the replacement. | Background writes can arrive after administrative changes. |
| 238 | Same provider model on two connections, one pinned workspace model | Refuse the first connection before billing. Repeat with an explicitly named connection. | Pin allows the same model through another eligible connection. An explicit connection cannot silently switch. | Separates model pinning from connection pinning. |
| 239 | Idempotent request, certainly uncharged refusal and no backup | Retry the same key after restoring the provider. Separately retry a successful request after its stored reply expires. | Released request can execute again. Expired successful reply gives `409 RESPONSE_EXPIRED` without another charge. | These two replay states require opposite behavior. |
| 240 | Stream with a controllable opening handshake | Disconnect before the upstream request is sent, then after sending but before response headers. | Unsent attempt releases its hold. Possibly billed attempt is conservatively accounted. Both free their slots. | Mid-stream cancellation does not cover either opening race. |
| 241 | Stream with final usage and terminal event | Disconnect exactly as the final event arrives, varying event order repeatedly. | One terminal state and settlement. A completed answer stays successful and replayable. | Prevents double settlement and losing completed replies. |
| 242 | Slow or non-reading streaming client alongside normal clients | Stop consuming bytes without closing the connection. Run fast requests concurrently. | Blocked stream terminates within configured bounds. Memory and slots recover. Other clients remain responsive. | Backpressure differs from an explicit disconnect. |
| 243 | Stand-in returning malformed or oversized successful responses | Send truncated JSON, invalid compressed data, a stream event over 32 MiB and a whole reply over 64 MiB. | Bounded memory, clear error, no unsafe retry, appropriate uncertain-cost accounting. | Provider failures can occur after HTTP 200. |
| 244 | Unknown-renewal plan, several workers and administrators | Race multiple `try-now` requests with the scheduled probe and an arriving successful renewal observation. | No probe storm, stale limit resurrection or reset of accumulated attempts. | Manual retries can conflict with background refresh. |

### High/medium — deployment, durability and performance

| ID | Setup | Steps | Expected result | Why it matters |
|---|---|---|---|---|
| 245 | Old and new workers sharing one sticky conversation | Let the new worker save a connection, the old worker move it, then the new worker continue. Repeat with overlapping completion. | New worker respects the later valid old-worker choice. No stale connection returns. | Migration 0038 exists specifically for this compatibility problem. |
| 246 | Mixed versions with a plan previously exhausted | Renew the plan, then record another exhaustion through an older worker. Update only the retry schedule afterwards. | Previous exhaustion timestamp is cleared for the new cycle. Retry scheduling preserves it appropriately. | Exercises the migration 0034 compatibility trigger. |
| 247 | Existing busy ledger before migration 0033 | Hold conflicting reservation and settlement transactions while starting the upgrading server. | Bounded lock retries, no interrupted billing or partially installed migration. A later start succeeds once locks clear. | Empty-database and ordinary rolling-update tests miss migration lock contention. |
| 248 | Two API instances during environment-key rotation | Start one with the new environment key, then restart the old instance with its previous setting. Test both keys and limits. | Deployment must prevent an obsolete instance restoring revoked credentials or obsolete limits. | **Likely operational defect.** Startup reapplies environment configuration. |
| 249 | One worker, two workspaces, large evidence datasets | Request identical reports concurrently, then another period and additional workspaces. Disconnect one waiting reader. | Identical reads share work. Conflicting excess reads receive `429 REPORT_BUSY` with retry guidance. Remaining readers and generation continue. | Evidence reads share the database pool with serving. |

**Two further performance measurements should accompany TL-242 and TL-249:** record per-workspace p50/p95/p99 time to first byte and completion, and compare quiet-workspace latency before, during and after noisy-workspace load. TL-204–214 currently lack a tenant-fairness measurement.

## 2. Expected results that conflict with the implementation

Paths below are relative to `apps/api/src/heimdall_api/`.

| Case | Discrepancy | Code |
|---|---|---|
| TL-011 | Replay preserves the response body and request ID, but does not reproduce all original response headers. `Heimdall-Model`, `Heimdall-Reason` and ignored-field headers are absent. | `generate.py:56–64`, `calls.py:151–156` |
| TL-032 | Three backups is the ordinary selection limit. Private routing supports **10** backup candidates. | `value.py:20–21`, `live.py:353–355` |
| TL-033 | A pinned model can still fail over between connections serving that model. “No failover” is too broad. | `preferences.py:141–142`, `calls.py:624–627,724–751` |
| TL-064 | `Retry-After` is not guaranteed on a provider 429. Missing, invalid and expired upstream hints can produce no header. | `calls.py:187–206,225–231`, `app.py:359–362` |
| TL-092 | Unknown charges are not guaranteed to be corrected within 24 hours. Only eligible attempts with provider request IDs can be looked up. The lookup window ends after 24 hours. | `adapters.py:49`, `ledger.py:1887–1902` |
| TL-101 | The operator cannot change the environment workspace's cap, RPM or concurrency through the operator route. It returns `409 SET_BY_ENVIRONMENT`. | `people.py:452–460` |
| TL-118 | Forbidden operations do not uniformly return 403. A developer attempting to manage another developer's key receives 404. | `keys.py:434–440` |
| TL-127 | Suspension blocks generation and connection additions, but does not block every change. Rename, own-key limit changes and reader settings can still be saved. | `access.py:390–395,422–433`, `preferences.py:893–900` |
| TL-135 | Foreign connection IDs supplied through `Heimdall-Connection` receive `403 CONNECTION_NOT_ALLOWED`, not 404 everywhere. | `connection_service.py:1418–1443` |
| TL-140 | Non-streamed calls finish after dispatch despite disconnection. Before dispatch, a disconnected caller can instead receive `499 CANCELLED` and generation is skipped. | `generate.py:72–74,480`, `calls.py:404–406` |
| TL-142 | A stream timeout before anything is sent can release the hold or move to another connection. A timeout does not invariably count the hold as spent. | `calls.py:482–509` |
| TL-143 | 60 seconds is the graceful-shutdown timeout, not a guarantee that every running request finishes. Background work receives a separate bounded wait. | `__main__.py:24,32`, `app.py:343–346` |
| TL-147 | HTTP loopback provider URLs are accepted. Some configuration errors group several variables rather than naming the exact offending one. | `config.py:205–207,282–283,302–305` |
| TL-165 | Program-key history does not support grouping by person. Only signed-in workspace usage does. History also includes own-key costs and unknown holds, so its total need not equal operator-cap expenditure. | `usage.py:63–80,236–264` |
| TL-215 | `/v1/catalog` deliberately returns `Cache-Control: public, max-age=300`. The middleware only supplies `no-store` when absent. | `model_list.py:115`, `guard.py:78–82` |
| TL-217 | A callback missing state, code or ticket produces `400 INVALID_REQUEST`. Browser requests may receive a 303 problem-page redirect. `401 SIGN_IN_FAILED` is only one failure path. | `people.py:277–283,303–310`, `errors.py:28–29`, `signin.py:53` |

### Stale library status

- **TL-168–173:** Evidence reporting is already implemented and registered in this checkout. See `people.py:405` and `evidence.py:263–282`.
- **TL-015 and TL-207:** Model-list optimization code is present in `model_listing.py:63–154` and used by `app.py:434–454`. Recheck their queued designation.
- The presence of implementation does not establish that these cases pass.

## 3. Features, settings or screens with no dedicated case

These are additional coverage gaps beyond the concurrency scenarios above.

| Area | Missing coverage |
|---|---|
| `GET /v1/usage` | Direct response contract for currency, cap, remaining, held, spent, key-level balance and optional own-key balance. `app.py:404–432` |
| Operator API | List workspaces and read/write routing and reader preferences through operator endpoints. `people.py:430–439`, `preferences.py:934–979` |
| Model aliases | Short model names, canonical IDs, alias recording on receipts and consistent restrictions when aliases are used. `model_identity.py:35–48,74–90` |
| Authentication headers | `x-api-key` versus `Authorization`, conflicting credentials and bearer scheme handling. `app.py:377–389`, `caller.py:18–21` |
| Outcome updates | Changing an existing outcome from the same source, preserving other sources, read-only key refusal and concurrent reports. `ledger.py:1715–1720`, `app.py:493–501` |
| Evidence calculation | Tests taking precedence over user reports, separate sign/report counting limits, week/month/quarter windows and truncation of caller-named kinds. `evidence.py:25–36,75–111,248–259` |
| Usage aggregation | More than 100 groups, `groups_left_out`, unassigned people and simultaneous key/person filters. `usage.py:24,217–224,236–247` |
| Request limits | Total 600-second body deadline despite continuous small uploads. TL-008 only tests the 30-second idle limit. `guard.py:25–29` |
| API-key controls | Never-expiring keys, 365-day expiry boundary, extended replacement grace up to 168 hours and attempts to alter environment-managed keys. `keys.py:33–34,57–58,80–82,441–442` |
| Plan configuration | Non-default `HEIMDALL_PLAN_BACKOFF_START_S`, `HEIMDALL_PLAN_BACKOFF_FACTOR` and `HEIMDALL_PLAN_BACKOFF_CAP_S`, including persisted schedules after restart. |
| Score storage | `HEIMDALL_SCORES_FILE`, custom cache location, unreadable or unwritable cache and startup with a cached score file while the remote source is unavailable. `config.py:211–228` |
| Deployment configuration | `HEIMDALL_HOST`, `HEIMDALL_PORT`, `HEIMDALL_API_URL`, `HEIMDALL_SITE_URL`, `HEIMDALL_WEB_BUILD_DIR` and consistency between browser routes and server-side API calls. |
| Models and key forms | **Select all shown**, partial pagination failure, cancellation of an outstanding selection and preserving manual changes while selection loads. `apps/web/src/components/workspace/model-list.tsx:76–86,159–173,241–245` |
| Sign-in screen | Distinct problem messages for failed sign-out, unavailable identity service, recent sign-up and daily sign-up exhaustion. `apps/web/src/app/workspaces/page.tsx:13–32` |

**Screen inventory:** Every routed page I found has at least broad coverage in TL-186–199. The missing browser coverage is primarily individual controls, failure states and cross-page behavior. I found no dedicated evidence or judge screen in this checkout.

## Recommended priority

Before treating the library as a release gate, prioritize **TL-218, 221–228, 231–233 and 248**. These address the highest consequences of incorrect behavior — disclosure of another caller's response, duplicate billing, spending beyond limits, surviving credentials after removal and restoration of obsolete credentials during deployment.