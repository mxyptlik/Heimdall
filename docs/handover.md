# Handover, 2026-12-28 UTC

Only codex/real-tests (codex-code) and codex/results (codex-results) are authorized. No merge. The earlier instructions below are historical.

## Integration fixes verified at 8cf2804

Lisbon follow-up. Go switch counter 9 of 15 including one local block. See choice_1228.md for the routed capture and direct client failure.

Auto complete. See system-tests/a/real/choice_1228.md. OpenRouter 21 of 45, Google 30 of 30, Go 12, 8 and 8 of 15 plus 6 of 15 on the switch counter. No further model calls. The Lisbon tool reply was empty.

All ten running-server checks passed. The three Go agent reruns passed with 3, 3 and 4 new calls. Before auto selection, Go counts are 9, 8 and 8, plus one switch call. OpenRouter 15 of 45. Google exhausted at 30 of 30. See system-tests/a/real/fixes_1228.md.

Order 3, 4, 5, 6, 7, 2, 8, 9, 10, 1. Targeted checks use mock providers. Pre-follow-up suite passed at 11d7972. API 3485 passed, 26 container cases deselected, one Starlette httpx deprecation warning. Web 329 passed in 35 files. All gates exited zero and the gate worktree was clean. See system-tests/a/real/fixes_1228.md for running-server checks.
- 3 done at a4b8241. Measure holds from the final provider payload. Targeted checks passed.
- 4 done at aca04db. Replan from the original caller request on failover. Targeted checks passed.
- 5 done at 59a55eb. Match interleaved tool deltas by call ID when indices are absent. Targeted checks passed.
- 6 done at b23e405. Settle malformed and unusable translated replies as failures. Targeted checks passed.
- 7 done at be041e8. Require delivery of translated streams and settle interrupted calls. Targeted checks passed.
- 2 done at 5ef541e. Keep temporary free refusals out of listings and expire availability snapshots. Targeted checks passed.
- 8 done at b6e1745. Read translated usage with the same token accounting as receipts. Targeted checks passed.
- 9 done at a78d83f. Preserve document titles and context through Chat translation. Targeted checks passed.
- 10 done at 6de4988. Report the checked tool settings throughout Responses replies. Targeted checks passed.
- 1 regression at 11d7972. Real Go rejected null output_config with HTTP 400. A stronger outbound assertion failed before 85acba4, which omits null on native Messages. All 65 targeted checks passed. At 85acba4 the repeat gate had 3,484 API passes, 26 deselected, the same Starlette warning and one failure. test_a_keys_own_limit_of_ten_lets_exactly_ten_of_40_in admitted 20 instead of 10. It passed in isolation in 0.88 seconds. Pytest exited 1. All other checks exited zero, including 329 web tests. The worktree was clean.

The test-only follow-up 8cf2804 starts the admission burst clear of a database minute boundary. The same boundary probe admitted 10 + 10 before and 10 + 0 after. All 24 key tests passed. Final suite passed at 8cf2804 with 3485 API passes, 26 deselected, the same Starlette warning, 329 web passes and all exit codes zero. Server code is unchanged from 85acba4.

At 8cf2804 Google reached 30 of 30. Do not call Google again. The local-only 901-second cooldown passed on 85acba4. Go now 6, 5 and 4 of 15 before agents. Native Messages passed and the document diagnostic passed at 2048 tokens after an inconclusive 250-token reply. OpenRouter remains at 15 of 45.

At 85acba4 the manual native Go recheck passed after the dry run. The prior 400 stop was cleared only for this corrected build and the counts were preserved. Google is now 27 of 30, OpenRouter 15 of 45, Go 5, 3 and 4 of 15 before agent reruns.

Live verification at 11d7972 added 7 Google requests (23 of 30 used), including two list reads. OpenRouter remains at 15 of 45. The Go native check counted against Claude Code, now 4 of 15. The other Go counters are unchanged. Keep the counters under /tmp/heim1228, including .heimdall-grid-google-fixes.json. The native 400 stopped that run. Only recheck it after the new gate.

## Earlier verification at 938bd7a

All nine real coding tasks passed after dry runs. Each agent fixed calc.py and ran the unchanged test. See system-tests/a/real/agents_{go,openrouter,google}_1228.md for selected reply words in order of first appearance.

| Agent | Go plan | OpenRouter free | Google |
| --- | --- | --- | --- |
| Claude Code | 3 | 3 | 4 |
| Codex | 3 | 5 | 3 |
| OpenCode | 4 | 4 | 9 |

OpenCode had one additional in-flight request at shutdown on Go and OpenRouter, included above. Google counts include list reads. OpenCode returned unsigned Chat tool history and Google refused it on call 4. A regression test failed before c4cfee9. After that fix, 288 targeted tests passed and a fresh dry run preceded the successful five-call rerun. The other eight real cells ran before this fix.

Switch-over and auto passed. See switch_1228.md and auto_1228.md. The decision model classified the translation and Heimdall selected the answering model. No further calls needed. Counters under /tmp/heim1228 include 11 Go calls (10 agent and one switch), 15 OpenRouter calls (12 agent, one switch and two auto) and 16 Google requests. Preserve these counts if temporary files disappear.

See gates_1228.md for the combined run and test-only fixes. Ready for owner review. No second suite or repeat of successful provider cells.

# Handover, 2026-12-27 about 17:00 UTC (codespace shut down on purpose)

## Branches
| Branch | Commit | State |
|---|---|---|
| task/t3-integration | e5bde74 | bugfix-3, checked, full suite 3141 passed (26 deselected), web 329/329, old/new 16/16, pushed by the owner's side |
| task/bugfix-4 | b583662 | OpenCode per-model formats, effort field per provider, own connection used by auto, hidden plan model, one busy host rests only its model, free OpenRouter models usable at any balance. Targeted files only. NOT separately checked since 405b278/f916610, no full suite, no server run |
| task/format-translation | ef603ca | messages and responses <-> chat, with b583662 merged. UNFINISHED: provider-field tests not rerun after the last fix, full suite not run, no separate check, no real call. Do not merge without the owner |
| task/ticks | this commit | real-run scripts and saved results. agent dry run unfinished |

## Part C, real, 16:49 UTC on bugfix-4 405b278 (system-tests/a/real/grid_c.md)
`auto` over free OpenRouter models: all 5 tasks answered (translate, code fix, summarise, maths, tool call), cost 0,
all by nvidia/nemotron-3.5-super-vl:free. The free decision model answered 429 in all five, so the model was picked
by the fallback rule: choosing BY the decision model is not proven in this run (it answered once at 16:39).
OpenRouter calls used on 12-27 by the script's count: 33 of 45.

## Proven with a real provider
Google and OpenRouter free: connect, list, plain, streamed, tool call. `auto` picking and answering on each.
Not proven: any coding agent, OpenCode Go, translation, switch-over, a second provider inside one auto run.

## Owner's rules
Only work that turns a real cell green. Dry run before every real call. Never say it works unless a real call showed it.
Free models only, no paid calls. One full suite and one server run for bugfix-4 and translation together.
At most two agents. Never read .env, no keys or account ids in the repo, no force push, owner merges.

## Next, in order
1. One separate check, one full suite, one old/new server run for bugfix-4 + translation (branch task/format-translation
   already holds both). Suite: /workspaces/review-swarm/combined-gate.sh then web-gate.sh, from a gate worktree
   (/workspaces/pm-gate) checked out at the commit; keys unset. Old/new: system-tests/a/old_new_servers.py
   (copy into an empty folder holding git worktrees `old` (e5bde74) and `new`; needs TEST_DATABASE_URL).
2. Real agent runs, after 00:00 UTC on 12-28:
       cd /workspaces/rv-facts && git fetch && git checkout --detach origin/task/format-translation
       mkdir -p ~/agent-clients && (cd ~/agent-clients && npm i @anthropic-ai/claude-code@2.1.358 @openai/codex@0.180.0 opencode-ai@1.19.6)
       export CLIENTS_DIR=~/agent-clients
       R="apps/api/.venv/bin/python /workspaces/rv-main/system-tests/a/clients_real.py --server /workspaces/rv-facts"
       $R --way go                                                    # dry run first, then:
       $R --way go --real
       $R --way openrouter --openrouter-model <a :free model with tools> --real
       $R --way google --real
   Caps: Google 30 calls at most, 10 per agent (enforced, stops at first quota or billing message, refuses before
   12-28 UTC). Go 15 per agent, plan only, pay-as-you-go off. OpenRouter 45 per UTC day.
   Dry runs passed: claude on openrouter and on go. Not rerun: codex, opencode, all Google (two earlier Google
   dry-run failures were faults of the fake; the fix is not proven).
3. Switch-over: system-tests/a/grid_cd.py --part d --providers openrouter,go (dry), then add --real.
   Python: /workspaces/rv-facts/apps/api/.venv/bin/python.

## Left out, to pick up later
Strict fakes and the sweep of other adapters for the five mistakes; two-counts report; bridge.py size.
Untracked scratch files left on the codespace disk only (not pushed): .verify-tmp/.review-tmp in old agent-t2/t3
worktrees, five probe scripts in /workspaces/verify-main. docs.mjs mode-only changes in three worktrees.
