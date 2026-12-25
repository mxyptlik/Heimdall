You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs and security defects you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values. Work in the builder worktree given below. Read the builder's original task (included below), then inspect `git status --short`, `git diff`, and any new untracked files.

Verify three things:
1. Functionality/correctness: compare implementation with the builder task and `docs/connection-routing.md`; read code closely for edge cases and logic bugs; run the targeted test file(s), `ruff check` on changed files, `ruff format --check`, and strict mypy. Run extra Python probes if useful to try to break it; any confirmed bug must be fixed and covered by tests.
2. Security/safety: secrets/API keys never logged or returned; auth headers correct; URL/redirect safety; untrusted input validation; error classification conservative (ProviderRefused only when certainly unbilled); no unsafe defaults or data leakage; workspace isolation/roles where applicable.
3. Test quality: tests assert meaningful behaviour, cover failure and security cases, use stand-ins only (no live keys), and are not trivial/skipped.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally in the worktree, add or adjust tests that prove the fix, and rerun targeted tests, ruff, and mypy. Preserve the builder's intended work; do not rewrite unrelated code. Do not run container tests. Return verdict PASS or FAIL with exact file/line evidence, exact commands/results, every bug found, and every fix made (with files changed and post-fix test evidence).

Worktree: /workspaces/agent-costs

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

Task: exact token-based cost calculation for providers that do not return a dollar cost. MODULE=`costs` (module `apps/api/src/heimdall_api/costs.py`, test `apps/api/tests/test_costs.py`). You may write ONLY these two files.

Read first: `money.py`, `pool.py`, `offer.py`, `formats/base.py`, `formats/chat.py`, `formats/messages.py`, `formats/responses.py`, `ledger.py` (Usage), `offer_card.py`.

Implement a pure module that, given an `Outcome` and the model/offer prices, returns an exact `Usage` with `cost_nanos` calculated from token usage. Requirements:
- Price sources: (a) `pool.Model` (prices in nanos per million tokens, with `above_tokens` tiers); (b) `offer.Offer` price lines (`input`, `output`, `cache_read`, `cache_write`, `per="million_tokens"`, ignoring tier/batch/region/detail/hours lines not applicable to a standard on-demand call; choose long-prompt `above_tokens` line when input exceeds threshold). Convert Decimal USD per million to nanos per million exactly, rounding costs up with `token_cost_ceiling`.
- Token breakdown: use the format's `token_usage(outcome)` result `(input_total, output, cache_read, cache_write)`. Input totals differ: OpenAI Chat/Responses `input_tokens` total already includes cached tokens; Anthropic Messages `token_usage` returns total = fresh + cache_read + cache_write. Normalize to fresh input = max(total - cache_read - cache_write, 0). Cost = fresh * input rate + output * output rate + cache_read * cache_read rate + cache_write * cache_write rate, each via `token_cost_ceiling`; never negative. If input or output token count is missing/None or prices are unavailable, return `None` (uncertain) rather than guessing. If all tokens are zero, cost is 0 is allowed only when usage truly reports zero tokens; check types carefully.
- API suggestion: dataclass `TokenPrice(input, output, cache_read, cache_write)` nanos per million; `price_from_model(model, input_tokens)`; `price_from_offer(offer, input_tokens)`; `cost_of(fmt, outcome, prices) -> Usage | None` or similar. Keep it mypy-strict and documented. Include `served_model` from outcome.
- Tests: exact nano arithmetic for Chat/Responses and Messages token shapes, cache tokens, long-context tier, offer price conversion Decimal, missing output returns None, missing cache price falls back to input like `pool.py`, no float rounding errors, zero tokens.
- Do not edit files outside your two files.


Focus: exact integer math, no float rounding; token breakdown for Chat/Responses vs Messages; cache tokens; long-prompt tier; offer price conversion Decimal; missing tokens returns None; zero tokens vs booleans/invalid; no negative cost.
