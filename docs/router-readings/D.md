# Reader D: Switchyard, Plano, claude-router, AutoMode, Intelligent-Model-Router

Paths are under `src/`. Nothing was run.

## 1. NVIDIA-NeMo/Switchyard (Rust, Apache-2.0)
**Decides.** Two tiers (capable, efficient). Stage router scores tool results: score = tanh(0.5 x (severity/0.7 + spinning + exploring - 1.5 x production - clean_production)). Severity is 0.3, 0.7 or 1.0, the worst of the last 3 results. It gives a tier only when p is more than threshold/2 from 0.5; else it asks a classifier, else uses a default. Compaction, a critical error or the same failure fingerprint twice force capable. Another mode serves the cheap model, then a judge reads the trajectory. It escalates after 2 verdicts in a row with the same category and new evidence.
**Again / stays.** Trigger is every request (default), each person's turn, or new session. Person = user role with a non-tool-result block, not a Codex environment block; an `x-initiator: user|agent` header overrides. Stuck = spinning (8+ messages, no writes, reads or new actions). Capable picks hold 2 turns. Escalation latches for good unless de-escalation is set. Optional cache check, off by default: stay if switch cost > max(stay cost, 2.5 x same usage priced on destination).
**Disqualifies.** Required labels set by the host.
**Unsure.** No pricing: keep the pick. No verdict: keep the streak. Context overflow or transport error on cheap: go capable.
**Results (vendor).** DeepSWE, 113 tasks x3: cheap only 62.5%, stage 72.9% (22.6% saving), strong only 72.3%. Terminal-Bench 2.1: escalation 79.8% at $123, classifier 79.4% at $109, strong only 77.2% at $149. Some rows are replays or single runs; costs are estimates. Their docs show routing that cost more than one model after losing cache.
**Useful.** Failure fingerprints with numbers and paths removed. Require "new evidence" and the same category before moving. Judge rule: an outside blocker (missing file, dead service) is not a reason to escalate. Note to the new model saying why it was called. Must change from two tiers to a pool.
**Avoid.** Permanent latch. First-decision-wins affinity.
**Read.** `algorithms/util/{affinity.rs:41-113, tool_signals.rs:258,1442,1609, stage.rs:39,267,396-461, cache_aware.rs:125, escalation.rs:138,371}`, `algorithms/escalation.rs:390-415`, prompts, `docs/benchmarks.md`. Not read: server, most other algorithms. Confidence-threshold default not found.

## 2. katanemo/plano (Rust, Apache-2.0)
**Decides.** A small router LLM picks route names from user-written descriptions, seeing only non-system, non-tool text, trimmed to 8192 tokens. First match wins. The route's model list is ranked by cheapest, fastest or as listed. No route: the requested model.
**Again / stays.** Every request by default. With `route_on_user_only`, only when the last message is user text left after removing system-reminder and hook blocks, or an image; else replay the warm binding. Then the money rule, only while cache is warm: switch cost = context x (new model's uncached input rate) - context x (current model's cached rate), crediting context still cached from an earlier visit. Free if <= 0. Else allowed while total switch spend <= X% of the session's "never switched" cost. Cold or changed system/tools: follow the router. Session = header, or hash of system, tools and first user message.
**Disqualifies.** Nothing on ability.
**Unsure.** Missing price: switch. Session store error: route without stickiness. Router call error: request fails (HTTP 500).
**Results.** None found in docs.
**Useful.** A per-session switch budget is a clear promise ("at most X% above never switching"). Add: output price, quality need, and a forced path for stuck.
**Avoid.** Gating on input cost only. Failing open on missing prices. Its loop and frustration "signals" only tag traces after the reply; they do not affect routing.
**Read.** `crates/brightstaff/src/handlers/llm/session_router.rs:1-620`, `handlers/llm/mod.rs:355-540`, `router/orchestrator.rs:43-57,281-401`, `affinity.rs`, `streaming.rs:555-575`. Not read: agent orchestration, gateways, signal detectors beyond headers.

## 3. alexei-led/claude-router (JS, MIT)
**Decides.** A classifier gives probability per tier. Up: jump 2+ tiers if mass >= 0.95; else 2 votes and mass >= 0.75 + 0.15 x tax/(tax+0.5). Down: cheapest tier with cumulative mass >= 0.9 + 0.08 x tax/(tax+0.5), 2 votes. Tax is the switch cost in dollars; down tax counts 5 future turns. Cold writes over $2 are blocked. Context limit 80%.
**Again / stays.** Reviews in the background every 4 requests. Same task = mid-turn, progress report, or continuation mass >= 0.7; downgrading inside it needs 8 requests and a checkpoint (passed tests; piped or `|| true` does not count). Person vs agent comes from the host's prompt origin (task-notification etc. are progress). Stuck = same normalised error twice with an edit attempt between: one tier up, hold 2.
**Disqualifies.** Missing model, unsupported effort, history incompatible, unavailable, excluded, context, images, cash cap. Provider errors hold a model, with doubling backoff.
**Unsure.** Keep. No advice 3 turns: session model. Optional engine: cheapest meeting demand, else strongest declared, else unrated, else current. Unrated is not zero.
**Results (author).** 45-test stage: Sonnet only $5.75, 42/45; routed $15.87, 44/45; Opus $22.01, 44/45. Switching was about $7.64. Three identical runs differed by one test: tiny sample.
**Useful.** Asymmetric bar rising with switch cost. Background review. The disqualifier list and the fallback ladder. Cache hit rate learned by idle gap.
**Avoid.** Moving for trivial turns: two cost more than both hard ones. Thresholds are untuned.
**Read.** `lib/policy.mjs:9-148`, `facts.mjs:42-130`, `decisions.mjs:28`, `cost.mjs:155-291`, `config.mjs:182-242`, `docs/`. Not read: UI, backlog contents.

## 4. mralexivy/AutoMode (TS, MIT)
**Decides.** Default policy in code is `legacy` (cheapest model/effort whose assumed capability covers the need; none does: strongest, flagged). Then switch gates: context fits (20% spare); mandatory floor moves at once; max 3 optional switches per task; up needs 2 votes (unless context < 20k); down needs no risk, confidence >= 0.85, and in the same task 8 requests plus a verified check. Warm down-switch: p25 of remaining requests (measured table) x per-request saving must exceed 1.5 x rewrite cost.
**Again / stays.** Only person-origin prompts (composer, bridge, sdk) open a decision; new task = judge says so at >= 0.7. Ordinary tool steps trigger nothing. Triggers: repeated check failure, first pass, compaction, cache expiry, files outside scope, plan mode. Short messages ("continue", "yes") handled by fixed rules; "are you sure" keeps at least the current level. Stuck: fingerprint by failing test names; classify defect, environment, flaky, already-failing-before. Weak evidence raises effort; strong moves model.
**Disqualifies.** Allowed list, provider breaker (3 failures, 5 min), context.
**Unsure.** Judge fails: keep model, raise risk. Low confidence: no downgrade.
**Results (author, one run per arm).** 30 tasks: auto 29/30 $9.50; Sonnet 30/30 $7.20; Opus medium 30/30 $14.54. README figures differ (other runs). Their note: tasks too easy to separate arms.
**Useful.** Failure classes; effort before model; cheap moments to switch (expiry, compaction); payback rule.
**Avoid.** Large state and two policies in one file; capability numbers are assumptions.
**Read.** `hooks/v4.ts` (entry, judge, policy flag), `lib/{triggers, failures, policy.ts:27,163-255, transition, optimizer, auto.ts:182-234, learn}`. Not read: experiment.ts, UI.

## 5. sherwinvishesh/Intelligent-Model-Router (Python, Apache-2.0)
**Decides.** A local trained encoder (unusable for us) gives task type and complexity 0-1; five bands. Order: pin, rule, type setting, tier, unsure action (escalate one/default/keep), min/max, context fit, availability fallback.
**Again / stays.** Each typed prompt. Typed = last user message with no tool_result, harness tags stripped. Short follow-up (<= 12 words, pointing-back opener) keeps the higher score. Up is free to happen. Down only if (cold write on weaker + rebuilding current's cache later) < staying warm, over 6 requests of 2000 in/600 out, learned from usage. Compaction, tool-less background calls and subagents are not rerouted. No stuck detection.
**Disqualifies.** Context, unavailability, limits.
**Unsure.** Default model; context never fits: send anyway. Missing price: stay. 404/403: skip for a while.
**Results (own).** Type accuracy 90.9%. But on 1,706 exam questions, predicted complexity vs real failure across 112 models: rank correlation 0.115 (prompt length 0.070). They mark it FAIL.
**Useful.** Honest test: judge a difficulty predictor against prompt length. Price the return trip.
**Avoid.** "that didn't work" treated as a follow-up. Openers like "and", "it" can start new tasks.
**Read.** `session.py`, `policy.py:186-400`, `proxy/{anthropic, server.py:179-301, routing, fallback}`, `docs/MODEL-REPORT.md`. Not read: CLI, UI, training.

## Three strongest ideas, ranked
1. Count "stuck" only when the same normalised failure returns after a real fix attempt, excluding environment and flaky failures, because this moves models on evidence instead of guesswork.
2. Make the bar to switch rise with the cache-rewrite cost, harder downward than upward, with cheap moments (new task, cold cache, compaction, passed check), because two reports here show careless switching costing more than it saves.
3. Look again often but separate "person spoke" from "agent working" (host origin or header first, then message shape with harness blocks stripped), because it keeps one task on one model yet still catches change.
