# 2026-12-28 UTC, codex/results and codex/real-tests only

Server ef603ca plus synthetic test data. Use HOME=/tmp/heim1228 for shared counters. Run individual cases with bash /tmp/heim1228/run TL-017-AGENT-PROVIDER, then add --real. The wrapper places scratch folders under /tmp. Never reset counts.

Old/new 16/16 and web 329/329 passed. See gates_1228.md. API suite running.
Auto passed on one real translation. See auto_1228.md. OpenRouter 15/45. Combined gates underway.
Switch-over passed. Go paused, OpenRouter answered, no further call to Go. See switch_1228.md. OpenRouter 13/45. Next auto.
OpenCode passed Google after c4cfee9 and a second dry run. 5 more calls, 9 total for OpenCode, 16 total for Google. All nine cells passed. Continue switch-over then auto then gates.

OpenCode Google first run stopped after 4 calls with HTTP 400 missing thought_signature on read. Google total 11. No quota or billing message. Fix native Chat then dry run again before using the remaining 6.

Codex passed Google in 3 calls including the list. Google total 7. Next OpenCode.

Google gemini-3.1-flash-lite passed Claude Code in 4 calls including the list. All Google dry runs passed. Next Codex then OpenCode. See agents_google_1228.md.

OpenRouter nvidia/nemotron-3.5-super-vl:free passed all three (3, 5, 4 including one interrupted OpenCode request). 12/45 used. See agents_openrouter_1228.md. Google dry runs pending.

Go plan passed for Claude Code, Codex and OpenCode (3, 3, 4 calls). OpenCode had an extra in-flight call at shutdown. See system-tests/a/real/agents_go_1228.md. Continue OpenRouter then Google, switch-over, auto, combined gates. Earlier branch instructions below are superseded.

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
