# Handover to Claude — Heimdall multi-agent swarm (2026-12-25)

You are taking over from the manager session (DeepSeek) that ran agents in the GitHub codespace `jubilant-adventure-x5wxgq6pq76w26xpj` (repo `mxyptlik/Heimdall`). Read this whole file first.

## 1. Hard owner rules (must keep following)

- **Merge gate:** show test/verification results and get the **owner's explicit OK before EVERY merge into `task/t3-integration`**. **Never** merge into `feat/connection-routing` or `master` without a separate explicit OK.
- Owner has said `"you have my ok"` after your READY message (Task 1 `0b656ee`, Task 2 `afc93bb`, order Task 3 → Task 1 → Task 2), but the per-merge results/OK gate is still the standing policy — show the exact results before each merge.
- Queue/merge order: **Task 3 (Fix4c) → Task 1 (`0b656ee`) → Task 2 (`afc93bb`, subject to our verification fixes) → cache-write 1h pricing fix → OpenAI chat-format fix → 5a reorder → 5b per-model disable**. P2-9 any time after Task 3; Item 4 after Task 2.
- Claude does not merge; manager/owner does the merges. (Now you are taking over the manager side.)
- Earlier owner decisions for Task 2: prices only from model-prices.com; models.dev never sets a price (only cross-checks: absent or >4x apart = price unused) and fills limits/abilities; no trusted price = model unused; last good prices max 7 days then stop + admin alert (error log only for now); Anthropic plain ids strict rule (`claude-opus-5-6` → `claude-opus-5.6`), dated ids unmatched, exactly one card; existing offer tables, no migration, raw provider rows filled at read time.
- Task 3 locked semantics/consensus: D1 no `_may_restore` policy recheck on successful settle-after-delete fallback; preserve live same-workspace S0, deleted/foreign S0 => NULL/delete; chooser filters policy at use. D2 `PreferenceStore.connection_for` anchors first existing key including fresh pending (`before` never pending); `_WITH_BALANCE`/`Ledger.session` skip fresh pending before ORDER/LIMIT. D3 do NOT bump `revision` on committed-only piggyback updates while a newer pending owner remains; bump on own finalize/pending takeover/newer success clearing writer/clean no-writer commit/pending CAS/sweep restore/rollback restore. Sweep protects only `running`; unknown/failed/succeeded/cancelled/missing owners restore committed baseline or delete no-baseline rows, preserve `committed_connection_id`/`committed_ticket`, no committed_ticket advance. Only confirmed success may commit fallback after sweep/ownership loss; late non-success must not adopt pending state; live owned non-success settle/`settle_unknown` retains pending T as before (no rollback). Pushed migrations 0027/0028 immutable; Bug 4 docs/test only, no 0029. `FOR KEY SHARE` deterministic ordering on connection/task ids before session row lock.
- MUST FIX before people use own keys: (1) Claude 1h cache writes billed at 5m price (`costs.py`, `formats/messages.py`) — branch `task/claude-cache-write-pricing` `351a2b8` exists, independent verification running/findings below; (2) Google thinking tokens probably not billed (`formats/chat.py` `token_usage` uses `completion_tokens`), confirm with **one cheap real Google call**, then bill Google output as `total_tokens - prompt_tokens`. Owner has added Codespaces secret `GOOGLE_API_KEY`; codespace needs a **restart** to inject it (restart kills agents — do it only after current agents finish; confirm presence without echoing value; never print/log key).
- Later non-blocking (from your READY message): send price alert to admin properly (today error log only); read full provider model lists with person's own key (Claude/Google currently first page only); lower the 32 MB download limit for the two price files.
- Live keys: only OpenCode Go live; others mark not tested live. Never read `.env` or print secrets.
- Owner instruction to me now: finish current swarms and hand over; my usage is ending.

## 2. Conversation history that matters

- Earlier long thread: Task 3 design debate (5 agents, R1–R3) converged on D1/D2/D3 + locked semantics above. Fixes 1a–1d merged at `09feee2`; fix rounds `a41403b`, `1a42f78`, `7065f99` on `task/t3-integration`. Migrations 0022–0028.
- Bug2 Round-3/4 findings were Task 3 blockers: sweep unknown ghost connection, `Ledger.session` pending `task_id` leak, mid-flight delete clearing committed S0, 0028 NULL doc nuance.
- I launched Fix4b (`task/t3-fix4b-sticky` `857057b`, base `7065f99`), then 4 Round-4 verifiers. Result: Session/Sweep/Integration mostly PASS, but **2 confirmed failures**:
  1. **High** (Verify4-Delete): `_commit_session_pin` committed-only branch with deleted serving target raises `asyncpg.exceptions.IndeterminateDatatypeError: could not determine data type of parameter $8` at `ledger.py:665` because `committed_ticket_sql` becomes bare `committed_ticket` leaving `$8` unreferenced while values still supplies ticket at position 8. Repro: prior S0; reserve A on `C_old` t1; newer B on `C_new` t2>t1 owns pending; delete `C_old`; settle A succeeded → crash. Same path for `settle_unknown`.
  2. **High/Medium** (Verify4-Sweep): late **non-success** settle after sweep (`cancelled`/unknown) currently calls `_commit_serving`/`_commit_session_pin` fallback and resurrects swept-abandoned pending connection (fresh row revived; restored baseline overwritten). Required: thread `ending.state`; only confirmed success may fallback-commit after sweep/lost ownership; non-success must preserve restored/deleted baseline; live owned cancel/uncertain retains T.
- I launched **Fix4c** (`task/t3-fix4c-sticky`, worktree `/workspaces/agent-t3-fix4c-s`, prompt `origin/task/t3-prompts:.t3-tasks/fix4c-s.md`, log `/workspaces/t3-fix4c-s.log`, done `/workspaces/t3-fix4c-done.txt`). It was still running at handover; check done/log and push state. It owns `ledger.py`, `docs/connection-routing.md`, sticky tests.
- You sent: "Also check Gemini billing (formats/chat.py, token_usage). Google probably leaves thinking tokens out of completion_tokens and only counts them in total_tokens, so we would bill too little. Confirm it with one cheap real call, then bill Google output as total minus prompt. Merge this before people use their own Google keys."
- You sent READY: "Task 1: task/scorecard-filter @ 0b656ee. Task 2: task/provider-fact-enrichment @ afc93bb. READY. Both pushed, not merged. You do the merges, with the owner's OK for each. Order: Task 3, Task 1, Task 2. Tested together on t3-integration 7065f99: 1,557 passed, 1 failed. ruff and mypy pass. The failure is test_two_refreshers_at_once_make_one_request, which also fails on original code (8 of 95 runs). All four reviews pass on both. Before merging: run the full suite on Linux, including test_workers.py and the container tests, which were not run here." Plus MUST FIX and later list above.
- Owner: "you have my ok", then "i have the key", then clarified "nooooo i meant secrets" (added `GOOGLE_API_KEY` as Codespaces secret). I accidentally sent `read -s GOOGLE_API_KEY` to the terminal; canceled with empty Enter, nothing captured, terminal back at prompt.
- Disk-full incident: codespace hit 100% during first Task 2 verification launch (SQLite "database or disk is full"); old T2 verify worktrees/branches were removed and all launched agents relaunched; disk currently ~81% used (~5.8 GB free on 32G) — watch it and clean `/workspaces/agent-*` worktrees + `.opencode-data-*` when done. `/workspaces/agent-t3-verify4-int` etc. removed; branches remain.

## 3. Branches, commits, worktrees (as of handover)

| Work | Branch | Commit | State / location |
|---|---|---|---|
| Target | `task/t3-integration` | `7065f99` | pushed; untouched by merges |
| Task 3 fix4b | `task/t3-fix4b-sticky` | `857057b` | pushed, base `7065f99` (contains Fix4 `166add6` + reconciliation) |
| Task 3 fix4c | `task/t3-fix4c-sticky` | not pushed yet at last check | worktree `/workspaces/agent-t3-fix4c-s`, log `/workspaces/t3-fix4c-s.log`, done `/workspaces/t3-fix4c-done.txt`; agent running |
| Task 1 | `task/scorecard-filter` | `0b656ee` | pushed, verified, queued after Task 3 |
| Task 2 | `task/provider-fact-enrichment` | `afc93bb` | pushed; **merge-base with target is `1a42f78`, not `7065f99`** (diff vs 7065f99 shows reversions; merge against 7065f99, don't be misled); READY from Claude, our independent verification findings below |
| Cache 1h fix | `task/claude-cache-write-pricing` | `351a2b8` | pushed (base `7065f99`); independent verification findings below |
| 5a reorder | `task/connections-reorder` | not pushed yet at last check | worktree `/workspaces/agent-5a-reorder`, log `/workspaces/5a-reorder.log`, done `/workspaces/5a-done.txt`; agent running from `7065f99` |
| Prompts/docs | `task/t3-prompts` | `2dc3295` (plus this handover commit) | all prompts + launchers in `.t3-tasks/`; fetch `origin/task/t3-prompts` |

Local Windows paths: repo `C:\Users\User\Desktop\Heimdall`; prompts worktree `C:\Users\User\AppData\Local\Temp\opencode\t3-prompts-wt`; integration worktree `C:\Users\User\AppData\Local\Temp\opencode\t3-integration-wt`.

### Agent status / where to get results

Codespace paths:
- Logs: `/workspaces/t3-verify4-{sweep,session,delete,int}.log` (done: all exit 0), `/workspaces/t1-verify-{func,bug,sec,int}.log` (done all exit 0), `/workspaces/t3-fix4c-s.log`, `/workspaces/t2-verify-{func,bug,sec,int}.log`, `/workspaces/cache-verify-{func,bug,int}.log`, `/workspaces/5a-reorder.log`.
- Done files (lines `<id> exit N`): `/workspaces/t1-verify-done.txt`, `/workspaces/t3-verify4-done.txt`, `/workspaces/t3-fix4c-done.txt`, `/workspaces/t2-verify-done.txt`, `/workspaces/cache-verify-done.txt`, `/workspaces/5a-done.txt`.
- Launch files: `/workspaces/t1-verify-launch.txt`, `/workspaces/t3-verify4-launch.txt`, `/workspaces/t2-verify-launch.txt`, `/workspaces/swarm-next-launch.txt`.
- Prompts/launchers in `origin/task/t3-prompts:.t3-tasks/`: `fix4c-s.md`, `launch-t3-fix4c.sh`, `verify4-*.md`, `t1-verify-*.md`, `t2-verify-*.md`, `cache-verify-*.md`, `5a-reorder.md`, `launch-swarm-next.sh`, etc.

At last check (before this handover):
- **Running (4):** Fix4c, T2-Integration, Cache-Integration, 5a reorder.
- **Done (6 groups):** T1 all 4; Verify4 all 4; T2-Func exit 0, T2-Bug exit 0, T2-Sec exit 0; Cache-Func exit 0, Cache-Bug exit 0. No exit codes non-zero except known killed duplicate in `t3-fix4b-done.txt` (`s exit 143` ignore; later `s exit 0`).
- If still running when you read this, inspect logs/done files; let them finish before restarting codespace. Background agents are `timeout 10800 opencode run -m opencode-go/deepseek-v4.1-flash` processes (opencode CLI authenticated in codespace; may still be usable).

## 4. Verification findings so far (read logs for full detail)

### Task 3 — Verify4 (branch `857057b`)
- **Session/Sweep/Integration:** committed-only readers parity, connection_for CAS anchor, test_tasks helper update, D1 no policy recheck, deleted target never resurrected, D3 revisions, locking all PASS on targeted checks; full non-container suite passed on branch (see `t3-verify4-int.log`).
- **Delete verifier FAIL:** `$8` IndeterminateDatatypeError in deleted-target committed-only path (fix in Fix4c).
- **Sweep verifier FAIL:** late non-success settle after sweep resurrects pending connection (fix in Fix4c). Also notes: `_write_pending`/`_update_pending`/`_write_pin_pending` don't pre-lock with `FOR KEY SHARE` (reserve-vs-delete race possible FK/deadlock, outside three mandated functions); sweep doesn't use `_claim_key`/pre-locks; committed-only updates omit updated_at/used_at (low).
- Residual risk from Delete verifier: deleted-target combined edge crash above.
- After Fix4c finishes: push check, targeted re-verification of both fixes (esp. deleted-target + newer pending owner settle/settle_unknown + newer settle/release; late cancelled/unknown after sweep with restored baseline and fresh deleted; live-owned non-success retains T), then full backend checks (ruff format --check, ruff check, mypy, full non-container suite) **plus web checks** (`pnpm install --frozen-lockfile` if needed, `pnpm --filter @heimdall/docs build`, `pnpm --filter @heimdall/ui typecheck`, `cd apps/web && pnpm test && pnpm typecheck && pnpm lint`), and Linux full suite including `test_workers.py` and container tests (`-m container`? check pytest markers/Docker availability) on exact candidate tip. Then show results + ask owner OK before merging Task 3 into `task/t3-integration`.

### Task 1 — `0b656ee` (queued after Task 3)
- Verdicts: Integration **PASS** (branch + merged temp tree), Bug **PASS**, Security **PASS**, Functionality **FAIL/caveat**.
- Branch suite: `1422 passed, 26 deselected` incl `test_workers.py` (34 tests pass). Merged temp copy with `7065f99`: **`1495 passed, 26 deselected`** (~5.5 min), clean merge. Scorecard `28 passed`. Ruff/format/mypy clean (`164 source files`).
- Docs counts: 770 → 708 models (48 embedding + 14 rerank removed).
- **Functionality FAIL/caveat:** `has_card()` guards architecture/modalities and `~` alias first, but other malformed OpenRouter fields can still abort the whole scorecard refresh: `build` accesses `canonical_slug` before gate, missing `name`/`pricing`/`created`/`is_open_weight`/`context_length`/`top_provider` or non-string `id` can crash `card()`/`prices()`/`_agent_scores()`; `docs/model-schema.md:9-16` says one bad entry skipped and reported, but skips are silent/unlogged; module docstring stale. Suggested minimal fix: filter `has_card`-eligible before constructing versions, use `.get`/skip invalid entries, log skipped ids, tests for missing required keys/non-string id; update docstring. Owner decision needed: accept as out-of-scope vs. small follow-up fix before merge.
- Other residual risks: `has_card` raises on missing/non-string id; empty modality lists `[]` accepted as valid; non-mapping model entries (`None`/string/list) crash `has_card`; modality internals not type-checked (e.g. `[5]` coerced via `str(kind)`); host fetch skips work for malformed architecture models; `host` only treats 404 as no hosts; retries up to 4; no response-size limit; downstream escaping not audited.
- Claude claim of 1440 merged with `1a42f78` not reproducible at HEAD directly (`1a42f78` not ancestor of `0b656ee`), but consistent.

### Task 2 — `afc93bb` (Claude READY; our check still incomplete)
- T2-BugSearch exit 0: targeted `test_offer_fact_enrichment.py` 97 passed; related suites 94 + 97 passed; did **not** reproduce the 1 failed full-suite test (likely flaky/environmental or combined tree). Findings (Low/Med):
  1. T2-Func **Medium:** extreme models.dev finite price (`"1e2000000"`) raises `decimal.Overflow` in `_believable` (`sources/fill.py:145-151`), failing whole reference refresh and freezing direct facts/cross-checks up to 7 days (store normalizes `offer_store.py:487`); fix bound/absorb arithmetic errors → disable only that price/model.
  2. T2-Func **Low:** `MOST_ENTRIES=1000` off-by-one (1001 accepted, 1002 refused; `sources/model_prices.py:67-68`).
  3. T2-Func **Low:** missing modalities become empty `reads/writes` frozensets attributed to models.dev; models.dev `can.settings`/`temperature` discarded (`models_dev.py:209-210,226-227`, `fill.py:33-47,102-113`).
  4. T2-Bug **Low:** `sources/model_prices.py:144-147` duplicate price-period start silently resolved (last wins); consider rejecting duplicates.
  5. T2-Bug **Low:** legacy `models_dev.fill_gaps` (`models_dev.py:361-367`) still copies models.dev prices if called directly (not used by production fill; misleading dead path; test asserts old behavior) — remove/gate/update tests.
  6. T2-Bug **Low/Info:** removed model-prices entries linger one successful refresh due to `MISSED_LIMIT=2` on reference rows (tested behavior; decide if reference rows should be immediate).
- T2-Security exit 0 findings:
  1. **High:** cache and long-prompt prices bypass models.dev disagreement/absent check — `fill._used()` keeps only `cost.input`/`cost.output` from models.dev, `_believable()` checks only usual input/output, yet `fill.fill()` copies entire `priced.prices` tuple including cache/tier lines used by `costs.price_from_offer`, `pool.Model.worst_case`, `plan.make_plan`. Repro: base agrees, cache_write 0.08 vs models.dev 10 (125×), cache_read 5×, 200k tier 5× → accepted, underbilling/worst-case hold wrong. Contradicts "disagreeing (>4x/absent) price can't drive hold/cost/serving". Fix: keep all models.dev lines and cross-check each `(what, per, when)` line with same 4×/absence rule; fail closed or drop unchecked lines; tests for cache/tier disagree/absent.
  2. **Medium:** unbounded period lists in model-prices processed before announced limit (`sources/model_prices.py:133-152`; check `len(later)` inside loop, cap all periods incl past).
  3. **Medium:** Anthropic/override matching bypasses provider/variant guards (`offer_matching.py:156-169`, `model_identity.py:101-137`): override path skips `_candidate()` checks — accepts card with `provider:"evil"`, missing provider, `variant:"batch"`, `maker:"evil"`. Fix reuse provider/variant checks; validate alias targets.
  4. **Medium:** source can be older than 7 days; future `published_at` extends acceptance window; suggested explicit time bound wrapping download/parse/source.read timeout.
  5. **Low:** one-day admin alert skipped if both alert thresholds crossed in one failure interval.
  6. T2-Bug also noted price cross-check gap only base input/output (same as Security High).
- Pending at handover: T2-Functionality (finished exit 0, findings above) and **T2-Integration** (ruff/format/mypy clean on 169 source files; full suite was still running). Read `/workspaces/t2-verify-int.log` + done file for full-suite result/failing test identity. Note task 2 branch base mismatch: merge-base `1a42f78` vs target `7065f99`; merge against `7065f99`.
- Because Task 2 has High/Medium findings, decide with owner whether Claude fixes them (likely push new commit on `task/provider-fact-enrichment`) before merge; our independent integration full-suite result still needed.

### Cache 1h fix — `351a2b8` (merge after Task 2)
- Diff: `costs.py` +93, `formats/base.py` +4, `formats/messages.py` +53, new `tests/test_claude_cache_write_pricing.py` +428.
- Cache-Functionality exit 0: generally works; findings:
  - **Medium/Low test gap:** no test for offer 60-min price winning over 2× input — mutation test passes even if offer 60m prices ignored; add one.
  - **Low:** unrepresentable offer 60m price returns `None` from `price_from_offer` (`costs.py:165-172`) rather than fallback `2*input` (fail-safe unknown settlement); decide.
  - **Low:** malformed breakdown types fall back conservatively? (see full log; one note "malformed counts maybe fallback"); `_merge_usage` last-wins nested lifetime keys; streaming SSE only unit-tested, not live.
  - Agent log says no 60-minute price in directly supplied `TokenPrice`/pool models falls back to 2× input as intended.
- Cache-BugSearch exit 0: findings:
  1. **High:** malformed explicit breakdown value silently downgrades all cache writes to 5-min price — `messages.py:250-263`, consumed `costs.py:222-225`. Repro offer input 0.1, 5m 0.125, 1h 0.2; usage input 700000, output 500000, read 200000, total writes 300000; valid mixed 5m=100000/1h=200000 → cost 374_500_000; with `cache_creation={"ephemeral_5m_input_tokens":"100000","ephemeral_1h_input_tokens":200000}` → cost 359_500_000 (all 300000 billed as 5m incl valid 200000 1h). Same for float/negative/bool 5m or negative 1h alongside valid 5m. `_write_counts` discards usable sibling whenever either explicit field invalid and returns `(reported, None, None)` → violates "never 5-minute". Fix validate explicit fields independently: if any explicit breakdown field present but invalid, don't price whole total at 5m — return unknown cost `None` (hold/unknown settlement) or price unresolved/residual conservatively at 1h; add tests strings/Decimal/floats/negatives/bools/None/non-dict.
  2. **Medium:** streaming merge lets later/out-of-order event overwrite final usage/breakdown counts (`messages.py:229-238`). Repro A delta then start → output 1, 1h 0, cost 124_500_500 instead of 374_500_000; Repro B ordered `message_start` breakdown 1h=200000 then `message_delta` `cache_creation_input_tokens:0` no breakdown → total becomes 200000 losing 100000 writes; shallow `{**existing, **found}` + nested `.update` overwrite cumulative counters. Fix precedence (don't overwrite non-zero with stale smaller/zero; prefer final delta unless breakdown key genuinely new); tests.
  3. **Low:** `TokenPrice.cache_write_1h` has `compare=False` (`costs.py:31`) so equality/hash ignores it; existing `test_costs.py:205` passes despite offer returning 200_000_000 vs expected None. Remove compare=False/update fixtures.
  4. **Low:** missing tests malformed breakdown types, out-of-order/reset streaming, common message_start-full/delta-output-only shape, `Model`/`price_from_model` 1h fallback, direct `TokenPrice.cache_write_1h is None` fallback.
  - Pre-existing residual: huge calculated cost can exceed PG bigint (no cap; `cost_of` unbounded, `gates.most_it_could_cost` ignores `cache_write_1h`; 2× fallback rounds after ceiling input conversion).
- Verified safe: standard 5m filtering unchanged; 60m price found by kept_minutes=60/per million/strict tiers/ignores batch/region/detail; zero honored; missing 60m uses 2× input never 5m; mixed exact ceiling cost; residual conservatively 1h; explicit counts win; no double counting; streaming and normal equal for well-ordered usage; other formats/providers unchanged; Usage.cache_write_tokens remains 5m+1h total; migrations untouched. Targeted 42 passed + 93 adjacent passed.
- Pending at handover: Cache-Integration (ruff/format/mypy clean on 169 source files; full suite running — read log + done file for totals/merge-tree result).

### 5a reorder (in progress)
- Prompt `origin/task/t3-prompts:.t3-tasks/5a-reorder.md`; branch `task/connections-reorder` from `task/t3-integration` `7065f99`; worktree `/workspaces/agent-5a-reorder`. Key requirement: existing route conventions, roles same as add/edit (`access().as_member(me, workspace, MANAGES_PEOPLE, grants=True)`), full ordered list of all workspace connection ids in one request, refuse missing/repeated/unknown/other-workspace ids atomically, persist `core.connections.position` (already exists; no migration expected), GET order reflects new order, new connections append, document + tests. Check done/log; when finished push and verify/review before 5a merge gate. Note docs/connection-routing.md conflict possibility with Fix4c (both append docs).

### Other queued work not started
- **5b per-model disable** straight after 5a: workspace never uses that connection for that model incl fallback; model still works via other connections; connection serves other models; if no connections left skip automatic choice and clear error when named; reversible; document/tests; own branch after 5a.
- **P2-9** after Task 3 (held because receipt/usage fields touch ledger/API owned by Fix4c): ONLY usage list + receipt connection fields including switched-to-another connection + reason if API provides; no policy/tree/options/key/try-now controls; no redesign.
- **OpenAI chat format fix** after Task 2 merged: send `max_completion_tokens` + `reasoning_effort`; keep Responses-only models on Responses; remove `FORMATS` restriction in `sources/fill.py` only after real-key test; show results + OK. (Shares `formats/chat.py` with Gemini billing; sequence after/with Gemini carefully.)
- **Item 4** after Task 2 (details in earlier thread/owner context; not yet scoped here).
- **Gemini billing** (`formats/chat.py` `token_usage`): owner added Codespaces secret `GOOGLE_API_KEY`. Restart codespace only after agents finish; restart flow below; then confirm env var present without printing, run one cheap real Google AI Studio OpenAI-compatible call (e.g. `gemini-2.5-flash` or cheapest available; request `usage` in response/stream), confirm whether `completion_tokens` excludes thinking tokens and `total_tokens` includes them, then implement Google output = `total_tokens - prompt_tokens` (and ensure cache/thinking handling doesn't double count; confirm how other usage fields look) with tests and re-verify. If Google doesn't expose prompt/total as expected, report real response evidence before coding.

## 5. Codespace access / operations

- Codespace: `jubilant-adventure-x5wxgq6pq76w26xpj`; VS Code browser tab `584516361` (`https://jubilant-adventure-x5wxgq6pq76w26xpj.github.dev/`), terminal selector `textarea[aria-label^="Terminal 1"]`; file server tab `584516367` (`https://jubilant-adventure-x5wxgq6pq76w26xpj-33923.app.github.dev/`), serves `/workspaces` read-only via `python3 -m http.server 33923 --bind 0.0.0.0 --directory /workspaces`.
- Terminal commands sent via browser tools: `tools.browse.fill({tab:"584516361", selector:'textarea[aria-label^="Terminal 1"]', value:"..."})` then `tools.browse.press({..., key:"Enter"})`; read files from codespace via `tools.browse.eval({tab:"584516367", expression:"(async()=>{const r=await fetch('/file?x='+Date.now());return await r.text()})()"})` or screenshot of terminal; if tab asleep use `tools.browse.tabs({})`, reload/restart.
- If codespace stopped: click Restart codespace, wait/reload workbench, open terminal via `+` / Ctrl+`; run `nohup python3 -m http.server 33923 --bind 0.0.0.0 --directory /workspaces >/tmp/h.log 2>&1 &`; reload tab 584516367.
- Keepalive: periodically run `echo keepalive > /workspaces/keepalive.txt` in the terminal (auto-stopped before; restarting kills running agents). No `/tmp` etc. for agent temp files — prompts instruct agents to stay in their worktree `.verify-tmp`/`.work-tmp`.
- Run agents pattern: `XDG_DATA_HOME=/workspaces/.opencode-data-<name> timeout 10800 opencode run -m opencode-go/deepseek-v4.1-flash --title "..." "$(cat /workspaces/<prompt>.md)" > /workspaces/<name>.log 2>&1 </dev/null` inside fresh git worktree with `uv sync --locked -q` (export `UV_LINK_MODE=copy`; uv at `$HOME/.local/bin/uv` or PATH).
- Disk: 32G total, ~5.8G free (81% used) at handover; earlier 100% full caused SQLite/opencode failures. Free space by removing old worktrees (`rm -rf /workspaces/agent-*` when reports collected; `git worktree prune` in `/workspaces/routing`) and `/workspaces/.opencode-data-*`/uv caches; keep logs/done files until reports captured. Check `df -h /workspaces`.
- `/workspaces/routing` is the main clone (currently on `feat/connection-routing`); don't merge there — merges/handovers via your own worktree and push.
- Test commands (from `apps/api`): `.venv/bin/ruff format --check src tests`, `.venv/bin/ruff check src tests`, `.venv/bin/mypy`, `.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider -m "not container" tests`. Check container tests with `-m container` and Docker availability (`docker ps`).
- Web checks (from repo root): `pnpm install --frozen-lockfile` if needed; `pnpm --filter @heimdall/docs build`; `pnpm --filter @heimdall/ui typecheck`; `cd apps/web && pnpm test && pnpm typecheck && pnpm lint`.
- Merge target `task/t3-integration` at `7065f99` (owner merge gate before each merge). Task 2 branch is based on `1a42f78`; merge cleanly against `7065f99` (Claude says combined cleanly; verify with `git merge-tree --write-tree` / temp merge).

## 6. Immediate next actions for Claude

1. Check codespace + remaining agents: `cat /workspaces/t3-fix4c-done.txt /workspaces/t2-verify-done.txt /workspaces/cache-verify-done.txt /workspaces/5a-done.txt`, `ps -eo pid,etime,args | grep 'timeout 10800'`; read remaining logs (`t3-fix4c-s.log`, `t2-verify-int.log`, `cache-verify-int.log`, `5a-reorder.log`). Let them finish; collect reports; push branches if agents finished and didn't push (`git ls-remote origin` check).
2. If Fix4c pushed: verify `task/t3-fix4c-sticky` (diff against `857057b`/`7065f99`, both failure repros fixed, targeted sticky/migration/e2e tests, ruff/mypy, full non-container suite incl `test_workers.py`, web checks, container tests if available). If anything fails, fix loop. Then SHOW exact results + ask owner OK; merge Task 3 into `task/t3-integration` (fast-forward/merge cleanly; push).
3. Task 1: Task 3 merged → verify merge cleanliness + full merged Linux suite incl `test_workers.py` (+ container tests if available), decide/surface Functionality caveat with owner; show results + OK; merge `task/scorecard-filter` (`0b656ee`).
4. Task 2: resolve our findings with owner/Claude (Security High cache/tier cross-check, Medium timeout/override matching, Func Medium overflow, Low gaps); wait for updated commit from Claude if fixes needed; verify independently incl full suite + `test_workers.py` + container tests; show results + OK; merge (Task 2 base mismatch handled). Then Item 4 can be scheduled.
5. Cache fix: resolve Cache-Bug High malformed breakdown + Medium streaming merge + add missing offer-60m test (possibly Claude/agent fix branch), verify; after Task 2 show results + OK; merge. Before people use own Claude keys this must be in.
6. Gemini billing: after agents finish, restart codespace to load `GOOGLE_API_KEY`, confirm env, run cheap real call, implement output = total - prompt if confirmed, tests, verify; gate/merge before own Google keys. Then OpenAI chat format fix (after Task 2) with real-key test requirements; then 5a (verify/finish/review branch) → 5b per-model disable; P2-9 any time after Task 3; keep periodic status reports/automation updated (manager automation `aut_2adea5c6f001FcG3iwuR3NNFwZ` was set every 5 min with old queue instructions; update or delete it when whole task completes).
7. Never auto-merge without showing results and getting owner's explicit OK; never merge into `feat/connection-routing`/`master` without separate OK.

## 7. FINAL UPDATE (after last parallel agent set — takeover complete)

Three final agents were launched and all exited 0:
1. **Fix4c-Verify** — read-only, exit 0, **PASS — `task/t3-fix4c-sticky` @ `7146087` ready for owner Task 3 merge gate**.
   - Both original failures reproduced on `857057b` (old: 13 failed/5 passed across 18 regressions) and pass on `7146087` (18/18): deleted-target no-advance SQL removes untyped `$8`; late non-success after sweep preserves restored baseline/deleted rows; live-owned non-success retains T.
   - Targeted sticky/migration/task/serving suites `158 passed`; e2e `47 passed`; ruff format/check/mypy clean (`169 files`); full non-container suite incl `test_workers.py`: **`1522 passed, 26 deselected` in 483.67s**.
   - `git merge-tree --write-tree HEAD origin/task/t3-integration` exit 0 (clean merge); D1/D2/D3 intact; 0027/0028 immutable, no 0029; scope exactly `ledger.py`, `tests/test_sticky_final.py`, `docs/connection-routing.md`.
   - Log `/workspaces/fix4c-verify.log`, done `/workspaces/fix4c-verify-done.txt`.

2. **Task 2 fixes** — exit 0, pushed **`task/t2-fixes` @ `3e28f05`** (from `afc93bb`) with all 12 findings addressed:
   - (`389` lines summary) cache/tier/context-over-200k retained in models.dev `_used()` and cross-checked line-by-line by `(what, per, when)` 4×/absence; unverified cache lines dropped, unverified base/tier prices make model unusable; models.dev prices bounded finite/sane with guarded Decimal; periods capped before processing + future overflow rejected; override/Anthropic matching requires provider agreement/variant/suffix guards/exact-one-card/alias target keyed provider; future timestamps rejected, freshness bounded by pub time + 7 days, shared explicit deadline for download/parse/follow/read; `_overdue` emits every crossed alert threshold; `MOST_ENTRIES` exactly 1000/refuses 1001; missing modalities unknown vs known-empty; temperature retained & fills `can.settings`; duplicate period starts rejected; legacy `models_dev.fill_gaps` no longer sets prices; reference miss tolerance documented; updated `docs/connection-routing.md` + `apps/api/README.md`.
   - Files: `sources/{fill,model_prices,models_dev,__init__}.py`, `refresh.py`, `offer_store.py`, `offer_matching.py`, `model_identity.py`, affected tests + new `tests/test_offer_fact_enrichment_fixes.py`, docs/README.
   - ruff format/check/mypy clean; affected suites `323 passed`; full non-container suite `1581 passed, 26 deselected`; follow-timeout regression passed.
   - Remaining risks: no live provider/model-prices fetch verification; timed-out thread work bounded from caller but threads not force-killed; reference rows keep intentional one-reading miss tolerance.
   - **Needs independent re-verification before Task 2 merge** (new commit; Task 2 original `afc93bb` superseded by `3e28f05`; merge base `1a42f78` vs target `7065f99` — merge cleanly against `7065f99`, verify combined tree).
   - Log `/workspaces/t2-fixes.log`, done `/workspaces/t2-fixes-done.txt`, worktree `/workspaces/agent-t2-fixes`.

3. **Cache pricing fixes** — exit 0, pushed **`task/cache-pricing-fixes` @ `af55c32`** (from `351a2b8`):
   - High fixed: `_write_counts` validates explicit breakdown fields independently; malformed fields never fall back to 5m pricing; valid siblings preserved; unresolved/residual billed conservatively at 1h; malformed breakdowns with no reported total return unknown cost `None`.
   - Medium fixed: streaming merge preserves cumulative maximum and per-key breakdown counts (out-of-order and zero resets cannot erase final usage/overwrite non-zero lifetime counts).
   - Low fixed: removed `compare=False` for `TokenPrice.cache_write_1h` + updated fixtures; tests added for offer 60m price winning over 2× input, malformed breakdown types, both streaming repros, common start-full/delta-output-only shape, `Model`/`price_from_model` fallback, direct `TokenPrice.cache_write_1h is None` fallback; unrepresentable offer 60m price returns `None` fail-safe documented/locked.
   - Files: `costs.py`, `formats/messages.py`, `tests/test_claude_cache_write_pricing.py`, `tests/test_costs.py`, `tests/test_offer_catalog.py`.
   - ruff format/check/mypy clean; targeted related suite `142 passed`; full non-container suite `1522 passed, 26 deselected`.
   - Remaining risk: pre-existing bigint/hold-cap edge around `gates.most_it_could_cost` left out of scope.
   - **Needs independent re-verification before cache merge** (new commit `af55c32` supersedes `351a2b8`; merge after Task 2).
   - Log `/workspaces/cache-fixes.log`, done `/workspaces/cache-fixes-done.txt`, worktree `/workspaces/agent-cache-fixes`.

**Current branch/state summary at takeover:**
- `task/t3-integration` @ `7065f99` — untouched, no merges performed by DeepSeek.
- `task/t3-fix4c-sticky` @ `7146087` — verified PASS, ready for Task 3 merge gate (still needs candidate-tip web checks + owner explicit OK).
- `task/scorecard-filter` @ `0b656ee` — Task 1 verified PASS with Functionality caveat; queued after Task 3.
- `task/t2-fixes` @ `3e28f05` — Task 2 fixes, needs re-verification + owner OK; supersedes `afc93bb` for merge.
- `task/cache-pricing-fixes` @ `af55c32` — cache fix repairs, needs re-verification + owner OK; after Task 2.
- `task/connections-reorder` @ `4a696fd` — 5a implemented/pushed, needs review/verification; merge after Task 3 per queue.
- `task/t3-prompts` @ latest (this file) — all prompts/launchers.
- Codespace: `jubilant-adventure-x5wxgq6pq76w26xpj`; 0 agent processes running; ~4.0 GB free (87% used); terminal tab `584516361`, file server tab `584516367` port 33923; keepalive `echo keepalive > /workspaces/keepalive.txt`.
- All agent logs/done files remain in `/workspaces/` (`fix4c-verify*`, `t2-fixes*`, `cache-fixes*`, earlier `*-verify*`, `5a-*`, etc.).
- **Automations:** 5-minute manager automation `aut_2adea5c6f001FcG3iwuR3NNFwZ` shut down/deleted at takeover; alert watcher deleted earlier. No automations should remain.

**Next actions for Claude:**
1. Run Task 3 candidate-tip web checks (pnpm docs/ui/web: install if needed, docs build, ui typecheck, web test/typecheck/lint) on `7146087` and show exact results + ask owner OK → merge Task 3 into `task/t3-integration`.
2. Task 1: verify merge + full merged Linux suite incl `test_workers.py` (+ container tests if Docker available); surface Functionality malformed-fields/logging caveat to owner; show results + OK → merge `0b656ee`.
3. Task 2: independently re-verify `task/t2-fixes` `3e28f05` (diff vs `afc93bb`, tests/full suite/static/diff review, merge-tree vs `7065f99`) → show results + owner OK → merge `task/t2-fixes` (not old `afc93bb`).
4. Cache fix: independently re-verify `task/cache-pricing-fixes` `af55c32` → show results + owner OK → merge after Task 2 (before own Claude keys).
5. Gemini billing: owner added Codespaces secret `GOOGLE_API_KEY`; restart codespace (now safe: 0 agents running) to inject it; confirm env present without printing value; run one cheap real Google call to confirm thinking tokens excluded from `completion_tokens`/included in `total_tokens`, then implement Google output = `total_tokens - prompt_tokens` + tests; show results + OK before use of own Google keys.
6. 5a review/verify `task/connections-reorder` `4a696fd`; show results + OK → merge after Task 3; then 5b per-model disable straight after.
7. OpenAI chat-format fix after Task 2 merged (`max_completion_tokens` + `reasoning_effort`; keep Responses-only models on Responses; remove restriction in `sources/fill.py` FORMATS only after real-key test).
8. P2-9 any time after Task 3 (usage list + receipt connection fields incl switched connection + reason if API provides; no policy/tree/options/key/try-now controls; no redesign). Item 4 after Task 2.
9. Later non-blocking: admin price alert beyond error log, full provider model lists with own key (Claude/Google first page only), lower 32 MB download limit for two price files.
10. Keep codespace alive, watch disk (was 100% full earlier), update/delete any remaining automation; never auto-merge without results + explicit owner OK; never merge `feat/connection-routing`/`master` without separate OK.
