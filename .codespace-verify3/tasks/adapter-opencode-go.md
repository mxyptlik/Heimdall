You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs and security defects you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values. Work in the builder worktree given below. Read the builder's original task (included below), then inspect `git status --short`, `git diff`, and any new untracked files.

Verify three things:
1. Functionality/correctness: compare implementation with the builder task and `docs/connection-routing.md`; read code closely for edge cases and logic bugs; run the targeted test file(s), `ruff check` on changed files, `ruff format --check`, and strict mypy. Run extra Python probes if useful to try to break it; any confirmed bug must be fixed and covered by tests.
2. Security/safety: secrets/API keys never logged or returned; auth headers correct; URL/redirect safety; untrusted input validation; error classification conservative (ProviderRefused only when certainly unbilled); no unsafe defaults or data leakage; workspace isolation/roles where applicable.
3. Test quality: tests assert meaningful behaviour, cover failure and security cases, use stand-ins only (no live keys), and are not trivial/skipped.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally in the worktree, add or adjust tests that prove the fix, and rerun targeted tests, ruff, and mypy. Preserve the builder's intended work; do not rewrite unrelated code. Do not run container tests. Return verdict PASS or FAIL with exact file/line evidence, exact commands/results, every bug found, and every fix made (with files changed and post-fix test evidence).

Worktree: /workspaces/agent-opencode-go

Builder task and constraints:
You are one coding engineer on Heimdall, working in your own git worktree in the GitHub Codespace. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only your targeted tests and checks.

Repo layout: Python/FastAPI backend in `apps/api`. From `apps/api`, use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests. Run targeted tests with `.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider tests/<your file>.py`. Run `.venv/bin/ruff format <files>`, `.venv/bin/ruff check <files>`, and `.venv/bin/mypy <files>` (strict config). Keep edits focused on files listed in your task; if you must edit another file, make the smallest change and report it. Preserve unrelated work. Check official provider documentation with web search/fetch where available; do not guess provider behavior, and record assumptions.

In your final report state: files changed, exact test/ruff/mypy result lines, design choices, and gaps/blockers.

## Adapter contract (mandatory)
Write ONLY:
- `apps/api/src/heimdall_api/adapter_<MODULE>.py`
- `apps/api/tests/test_adapter_<MODULE>.py`

Do not edit shared files (`provider.py`, `adapters.py`, `calls.py`, `app.py`, etc.). Do not import from `adapters.py` at runtime. Export a factory:
`def make_adapter(client: httpx.AsyncClient, route: object, idle_timeout_s: float) -> <CLASS>`
`route` is duck-typed with attributes `.provider: str`, `.base_url: str`, `.api_key: str`, `.session: str | None`, `.connection_id: uuid.UUID | None`.
The returned adapter must implement:
- `async def open(self, fmt: Format, body: bytes, *, stream: bool, sent: asyncio.Event | None = None) -> Upstream`
- `async def look_up(self, generation_id: str) -> Usage | None`

Read first: `apps/api/src/heimdall_api/provider.py`, `formats/base.py`, `formats/chat.py`, `formats/messages.py`, `formats/responses.py`, `connections.py`, `adapters.py`, `sse.py`. Use `Upstream`, `ProviderRefused`, `ProviderUncertain`, `read_all` from `provider.py`, `Format` from `formats/base.py`, `Usage` from `ledger.py`. On HTTP 200 return `Upstream(reply, generation_id_or_none)` with the reply body still unconsumed. Set `sent` via the httpx trace extension on `send_request_headers.started` exactly as `provider.OpenRouter` does. Error rules:
- `httpx.ConnectError`, `ConnectTimeout`, `PoolTimeout` before sending -> `ProviderRefused(None)`.
- Other `httpx.HTTPError`: before `sent` -> `ProviderRefused(None)`; after `sent` -> `ProviderUncertain(...)`.
- HTTP error statuses: raise `ProviderRefused(status, reason=...)` ONLY when the provider certainly did not start/bill the call; otherwise raise `ProviderUncertain(generation_id_or_none)`. Never classify ambiguous 5xx or timeouts as refused.
- Close non-200 reply bodies after reading error content, and never log keys, auth headers, or request bodies.
Tests must use `httpx.MockTransport` only (no live calls, no real keys) and cover: success JSON and stream request, method/path/auth headers, body cleanup if applicable, refusal vs uncertain classification, error reason parsing, and `look_up` when supported.

Task: OpenCode Go subscription serving adapter. MODULE=`opencode_go`, CLASS=`OpenCodeGoAdapter`.

Implement the adapter contract for provider `opencode-go`:
- Default base URL `https://opencode.ai/inference/go/openai/v1` (use `route.base_url`), auth `Authorization: Bearer <key>`.
- Always send header `x-opencode-session`: `route.session` when non-empty, otherwise generate `heimdall-<uuid4 hex>`. Do not reuse another user's session.
- Supports only `chat_completions` (`fmt.name == "chat"`, path `/chat/completions`). Raise `ValueError` for unsupported formats.
- Remove OpenRouter-only body fields `provider` and `plugins` if present; otherwise preserve bytes.
- `look_up` returns `None`. Preserve response body exactly on 200 so existing `Chat.usage` sees `usage.cost` (plan calls show `cost: 0`) and `usage.opencode` (`billing_source`, `list_cost`, `allowance`).
- Observed error shapes (use these in tests): `{"type":"error","error":{"type":"MissingSessionID","message":"Request is missing x-opencode-session ..."}}`; OpenAI-compatible `{"error":{"message":...}}`; plan-limit/quota errors may use 402/403/429. Verify docs/observed responses; map certain unbilled errors to `ProviderRefused` with safe reason and mark plan-limit reason text visibly (e.g. contains limit/quota/plan). Ambiguous 5xx uncertain. No privacy flag.
- Unit tests cover generated and supplied x-opencode-session, Bearer auth, chat path, body cleanup, success usage shape preserved, MissingSessionID/limit errors as refused, 500 uncertain, sent event, look_up None.


Focus: chat only; x-opencode-session supplied/generated; Bearer; OpenCode error shapes MissingSessionID/limit; 200 usage.opencode preserved; 5xx uncertain; no leakage; stream response unconsumed.
