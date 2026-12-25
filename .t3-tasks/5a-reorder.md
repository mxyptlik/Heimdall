You are implementing Heimdall task **5a — connection reorder** on branch `task/connections-reorder` in worktree `/workspaces/agent-5a-reorder`. Create the branch from `origin/task/t3-integration` (currently `7065f99`) — run `git fetch -q origin task/t3-integration` first.

Rules: stay inside your worktree for every file read, command and temp file (`.work-tmp/`; never /tmp, /home, other `/workspaces/agent-*` worktrees or external paths — permission rejections abort runs). Never read `.env` or print secrets. Do not touch other worktrees. Do NOT merge into `task/t3-integration`, `feat/connection-routing` or `master`; commit on `task/connections-reorder` and push to origin.

Read AGENTS.md, docs/connection-routing.md, apps/api/AGENTS.md if any, `apps/api/src/heimdall_api/connection_routes.py`, `connections.py`, `connection_service.py`, `connection_policy.py`, `preferences.py` (read-only understanding), `plan_routes.py`, existing connection tests, and docs for API/route conventions.

Owner requirement (5a):
- **Reorder connections** using existing connection route conventions.
- **Same roles as add/edit**: `access().as_member(me, workspace, MANAGES_PEOPLE, grants=True)` and same auth/private/error conventions as existing add/change/delete routes.
- Client sends the **full ordered list of all workspace connection ids in one request** (no partial list).
- **Refuse** requests with missing connections, repeated ids, unknown/other-workspace connection ids, wrong types/extra fields (follow existing ApiError status/code conventions; do not silently ignore or partially apply). Validation + update must be atomic (no order change on refusal), handle duplicates/malformed UUIDs cleanly (FastAPI 422 or existing style).
- Persist into existing `core.connections.position` order (connection ordering already drives `ORDER BY position, created_at, id` in connections.py); keep `GET /v1/workspaces/{workspace}/connections` returning the new order, and keep existing list/eligibility/chooser semantics consistent with position. New connections continue to append at the end. No schema migration unless strictly required (strongly prefer none; inspect existing schema/constraints first).
- Check concurrency/transaction safety consistent with store methods (`conn` usage/locking if existing store pattern); if there is an existing migration/check constraint on position handle idempotently. Be careful other active work owns `ledger.py`, `costs.py`, `formats/`, `sources/`, `docs/connection-routing.md` (append a new section at the end to minimize conflict).
- Update `docs/connection-routing.md` (or appropriate existing docs where connection API routes are documented) with the new endpoint, payload, roles, refusal rules and semantics.
- Add thorough tests: happy path order + GET output; owner/admin allowed; ordinary member/unauthorized refused same as add/edit; missing id, duplicated id, unknown id, other-workspace id, empty list when workspace has connections, non-list/wrong payload refused atomically; new connection after reorder appends; ordering affects chooser/eligibility as expected (where applicable); grants behavior.

Out of scope: 5b per-model disable, UI, ledger/sticky logic, pricing/sources, OpenAI/Google formats. Do not touch those files.

Verify before finishing: `cd apps/api && .venv/bin/ruff format src tests && .venv/bin/ruff format --check src tests && .venv/bin/ruff check src tests && .venv/bin/mypy`; run targeted connection/plan/e2e tests; run full non-container suite if time allows. Finish with concise summary: endpoint/body/status codes, files changed, tests run/results, remaining risks.
