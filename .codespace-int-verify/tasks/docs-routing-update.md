You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs, security defects, omissions, and edge-case failures you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values.

Read the builder task included below, then inspect `git status --short`, `git diff`, and new untracked files. Verify:
1. Functionality and omissions against the builder task, `docs/connection-routing.md`, and existing APIs/tests; run targeted tests, ruff format/check, strict mypy, and extra probes to try to break it.
2. Security/safety: secrets never in logs/repr/decisions/receipts; auth/URL/redirect safety; validation; conservative error handling; workspace isolation/roles; spending cap/hold invariants.
3. Test quality: meaningful assertions, failure/security cases, no live keys, no skips.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally, add/adjust regression tests, and rerun targeted tests, ruff, mypy. Preserve intended work; do not rewrite unrelated files. Do not run container tests. Do not fix unrelated known failures from other worktrees unless your task owns that file. Report verdict PASS or FAIL with exact commands/results, bugs found, fixes made, files changed, and remaining gaps.

Worktree: /workspaces/agent-docs-routing

Builder task:
You are one coding engineer on Heimdall in the GitHub Codespace. Work only in your given worktree. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only targeted tests/checks. Use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy` from `apps/api`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests.

Base branch `feat/connection-routing` at commit `e679b24` already contains all builder and verifier work: provider adapters (`adapter_*.py`), registry placeholder (`adapters.py`), `costs.py`, `choosing.py`, `offer_matching.py`, `plan_usage.py`, migrations 0016-0018, connection stores/routes, receipts/usage attribution. Read the relevant files and existing tests before changing anything. Preserve unrelated work; make focused changes; add regression tests for every behavior and fix. Do not revert existing changes. Other integration agents work in parallel in other worktrees, so do not assume their changes exist yet; implement clean interfaces and document assumptions.

Run `.venv/bin/ruff format` on changed files, `.venv/bin/ruff check` on changed files, `.venv/bin/mypy` on changed source/test files, and targeted pytest. Final report: files changed, exact commands/results (tests, ruff, mypy), wiring/API added, gaps/blockers.

Task: documentation update for connection routing and subscription decisions.

Own edits: `docs/connection-routing.md`, `docs/model-schema.md`; no code changes.

Requirements:
1. Update `docs/connection-routing.md`:
   - Replace the outdated "This design is not built yet"/"Still to build" status sections with an accurate status report reflecting implemented foundation and integration work now on branch `feat/connection-routing` (adapters for OpenRouter, OpenAI, Anthropic, Google AI Studio, OpenCode Go, OpenCode Zen, Vercel, costs fallback, encrypted workspace connections, keyed refresh, connection chooser, offer matching guard, plan usage store/fetch, receipts/usage attribution, leaving cleanup). Mark remaining pending work honestly (frontend pages, full-system/live verification, keys still needed for OpenAI/Anthropic/Google/Vercel/OpenRouter paid, OpenCode Go live key available, etc.).
   - Record the subscription decisions from the completed local feasibility report:
     - **ChatGPT/OpenAI plans (Plus/Pro/Business/Enterprise): not supported as a provider connection.** Official Sign in with ChatGPT OAuth exists, but its terms require tokens stay local under user control and forbid general-purpose API access for other tools, pooling/sharing, or fulfilling another user's requests; our workspace-shared encrypted gateway is incompatible. Headless use requires manual browser/credential transfer. Codex access tokens are Business/Enterprise-only and not general API credentials. Use an OpenAI Platform API key; eligible plans can claim API credits into a linked org.
     - **Claude Pro/Max subscriptions: not supported as a provider connection.** Anthropic permits native apps/Claude Code subscriber use but forbids third-party apps offering Claude.ai login, routing through Free/Pro/Max/Ultra plan credentials, and collecting/storing/intermediating Claude.ai credentials/session tokens. Use an Anthropic Console API key; Max/Ultra/Team may claim monthly API credits into a Console org; Pro cannot.
     - **OpenCode Go: fits and is supported** as a plan connection via encrypted bearer API key; document official usage endpoint `GET https://opencode.ai/inference/go/v1/usage` shape (rolling 5-hour/weekly/monthly status/percent/resetsAt) and that only error/usage-based limits are known for OpenAI/Anthropic keys.
   - Keep the original design principles (ordering, auto-switch wording, failover rules, cap, receipts) and correct the "ChatGPT plan: error when limit reached" table row to say subscription sign-in is not supported; OpenAI API key limits are error-based.
   - Update "Proven so far" counts only where accurate from repo state; do not claim live verification that did not happen.
2. Update `docs/model-schema.md` "Not yet": remove "sign-in with a ChatGPT plan" as planned; point to the rejection decision, keep keys encryption note aligned (encrypted connections are now built).
3. Run `git diff --check`; no tests needed. Report files changed and remaining doc uncertainties.


Focus: docs claims match actual code/repo state; no false live verification; subscription decisions accurately recorded (ChatGPT plans and Claude Pro/Max rejected, OpenCode Go fits, usage endpoint details); model-schema updated; markdown diff check; report any factual inaccuracies without changing code.
