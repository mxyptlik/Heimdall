You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs and security defects you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values. Work in the builder worktree given below. Read the builder's original task (included below), then inspect `git status --short`, `git diff`, and any new untracked files.

Verify three things:
1. Functionality/correctness: compare implementation with the builder task and `docs/connection-routing.md`; read code closely for edge cases and logic bugs; run the targeted test file(s), `ruff check` on changed files, `ruff format --check`, and strict mypy. Run extra Python probes if useful to try to break it; any confirmed bug must be fixed and covered by tests.
2. Security/safety: secrets/API keys never logged or returned; auth headers correct; URL/redirect safety; untrusted input validation; error classification conservative (ProviderRefused only when certainly unbilled); no unsafe defaults or data leakage; workspace isolation/roles where applicable.
3. Test quality: tests assert meaningful behaviour, cover failure and security cases, use stand-ins only (no live keys), and are not trivial/skipped.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally in the worktree, add or adjust tests that prove the fix, and rerun targeted tests, ruff, and mypy. Preserve the builder's intended work; do not rewrite unrelated code. Do not run container tests. Return verdict PASS or FAIL with exact file/line evidence, exact commands/results, every bug found, and every fix made (with files changed and post-fix test evidence).

Worktree: /workspaces/agent-openrouter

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

Task: OpenRouter serving adapter. MODULE=`openrouter`, CLASS=`OpenRouterAdapter`.

Implement the adapter contract for provider `openrouter`:
- Default base URL `https://openrouter.ai/api/v1` (use `route.base_url`), auth `Authorization: Bearer <key>`.
- Supports all formats (`fmt.path`: `/chat/completions`, `/messages`, `/responses`).
- Keep OpenRouter-only body fields (`provider`, `plugins`) untouched; OpenRouter understands them.
- Capture generation id from `x-generation-id` only when it matches `gen-[0-9A-Za-z-]{1,120}` (same as `provider.OpenRouter`).
- `look_up(generation_id)`: GET `{base}/generation?id=...` with auth headers, timeout 20, exact `Decimal` parsing, parse `data.total_cost` with `formats.cost_nanos`, count native_tokens_prompt/completion/cached, `served_model` via `clean_text`, return `Usage`; return `None` on non-200/unparseable/errors.
- Errors: OpenRouter error JSON is `{"error":{"code":...,"message":...}}`. Refused statuses are 400, 401, 402, 403, 404, 413, 422, 429, 503; 502 is refused only when OpenRouter itself wrote `error.code == 502` and no generation id; otherwise uncertain. Read body for 400/413/422/404/502 to extract a safe reason (message capped 500); for 404 set `privacy=True` only when reason matches `\bdata policy\b` case-insensitively. Model-caused 404 without privacy has reason None or safe reason? Match `provider.OpenRouter` behavior.
- Unit tests should verify auth, all three paths, generation id regex, generation lookup exact cost, 402/429 untried refusal, 404 privacy, 502 own-error vs ambiguous, connection failure before/after sent event.


Focus: all three paths; OpenRouter body provider/plugins preserved; generation id regex; look_up exact cost; 404 privacy; 502 own-error vs ambiguous; auth/key never logged; streaming response unconsumed; sent event.
