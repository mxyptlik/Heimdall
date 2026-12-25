# One model, many places to get it

Written 2026-12-24, from the user's request. Updated 2026-12-25 with the build status. It builds on the schema with cards and offers.

## What the user sees

Each model once. Behind it, the connections that can serve it. Nobody has to choose a connection. A page shows each connection with how much is used and when it renews, and an answer's receipt says which connection was used and why.

## How a connection is chosen

1. Rule out connections that cannot serve this request: refused, resting, used up, too small a window, a missing ability, or against the customer's privacy rule.
2. A model's cost is what it costs through its best remaining connection. The usual best-value rule then picks the model.
3. Among that model's connections, take the first that applies:
   - the one this conversation is on, because its cache is there;
   - a plan with allowance left, and of several the one that renews soonest, since what is unused is lost;
   - the cheapest one that is paid by use.
4. If it turns out to be used up, mark it until it renews and send the same request, for the same model, through the next one. Only before any of the answer has arrived, and only when the first call certainly cost nothing.

A user can put connections in their own order or turn one off for a model.

## How we know what is left

| Connection     | What it tells us                                                                                                                        |
| -------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| OpenCode Go    | An endpoint gives the share used (`percent`) and renewal time (`resetsAt`) for the rolling 5-hour, weekly and monthly limits            |
| OpenAI API key | An error when a limit is reached. Subscription sign-in with a ChatGPT plan is not supported (see "Subscriptions and provider accounts") |
| Anthropic key  | An error, with how long to wait for a rate limit. None for a spending limit                                                             |
| OpenRouter key | The credits endpoint gives credits used and left; no renewal time is documented. Errors may carry an explicit reset                     |

Where the renewal time is unknown, try again now and then with growing waits, and show "unknown", not a guess.

## Not the same thing twice

Offers of one model can differ in window, price, privacy and how it is run. Each keeps its own facts. Two offers count as one model only when they match the same card, so a wrong match would send a request to a different model. No match is safer.

## When a plan runs out

Decided by the user on 2026-12-24: **switching to a paid connection is on by default.** Someone who connects a pay-as-you-go account means to use it.

- While connecting one, the page says so in plain words, with the switch beside it: "When your plan runs out, Heimdall carries on with this account, and you pay for what it uses. You can turn this off here or later in Settings."
- The switch belongs to each paid connection. When it is off, that connection is used only if the user names it.
- The spending cap always holds, switched on or not.
- The usage page and the receipt show when a request went to a paid connection because a plan had run out.
- When the plan renews, new conversations use it again. One already under way moves back only if that is worth losing its cache.

## Subscriptions and provider accounts

Decided from the completed local feasibility report (2026-12-25):

- **ChatGPT/OpenAI plans (Plus, Pro, Business, Enterprise): not supported as a provider
  connection.** Official Sign in with ChatGPT OAuth exists, but its terms require tokens to stay
  local under the user's control and forbid general-purpose API access for other tools,
  pooling or sharing, or fulfilling another user's requests. Heimdall's workspace-shared
  encrypted gateway is incompatible with those terms. Headless use would require manual browser
  or credential transfer. Codex access tokens are Business/Enterprise-only and are not general
  API credentials. Use an OpenAI Platform API key instead; eligible plans can claim API credits
  into a linked organisation.
- **Claude Pro/Max subscriptions: not supported as a provider connection.** Anthropic permits
  subscriber use in its native apps and Claude Code, but forbids third-party apps offering
  Claude.ai login, routing through Free/Pro/Max/Ultra plan credentials, and collecting, storing
  or intermediating Claude.ai credentials or session tokens. Use an Anthropic Console API key
  instead; Max/Ultra/Team may claim monthly API credits into a Console organisation, while Pro
  cannot.
- **OpenCode Go: supported as a plan connection.** It fits because a workspace connects it with
  an encrypted bearer API key. The official usage endpoint is
  `GET https://opencode.ai/inference/go/v1/usage` with `Authorization: Bearer <token>`. Its
  `usage` object has `rolling` (the 5-hour limit), `weekly` and `monthly`; each has `status`
  (`ok` or `rate-limited`), `percent` (0 to 100) and `resetsAt`. Serving replies also report
  `usage.opencode.allowance`, `usage.opencode.list_cost` and `usage.opencode.billing_source`
  (`free`, `balance`, `go`, `go-plus` or `byok`). For OpenAI and Anthropic keys only
  error/usage-based limits are known: OpenAI API key limits are error-based (a renewal comes
  only from an explicit `Retry-After`/`Retry-After-Ms`, never guessed), and Anthropic keys
  report `429` with `retry-after` for a rate limit and no reset time for a spend cap. OpenRouter
  credits come from `GET https://openrouter.ai/api/v1/credits`.

## Status report — 2026-12-25 (integration verified)

Checked on the integration branch after the builder and verifier commits through `3e49120`.
**The request-serving path is wired through workspace connections and the adapter registry.**
This section supersedes the earlier foundation report below.

### Verified in the merged request path

- `Answers` resolves each chosen model through `ConnectionService`, which reads stored
  encrypted connections, stored offers matched by card identity, and stored plan snapshots,
  then asks `choosing` for the connection. `Plan` carries the ephemeral route, connection
  attribution and the chosen offer for pricing. `Calls` dispatches through `adapter_for`, uses
  the calculated-cost fallback when a provider reports tokens without a dollar cost, and marks
  plan-to-paid fallbacks.
- `Answers` now builds the per-request `LiveRouter` view with `LiveRouter.with_offers` from the
  workspace's stored offers, so automatic model choice uses the best eligible connection's
  price instead of only the scorecard's price. A workspace with no stored connections still
  uses the original environment-configured OpenRouter path.
- Stored offers resolve only by proven card identity; free/variant lookalikes stay unmatched.
- Sticky conversation connections persist across turns for `auto` routing. Named-model requests
  do not read or save the conversation connection pin. A named connection header overrides
  `auto_switch` for that connection; a disabled or ineligible connection is still refused. A
  conversation on another workspace's connection id never reaches that workspace's connection.
- Same-model failover is attempted only for a certain pre-byte refusal (`ProviderRefused`).
  Uncertain 5xx responses and streams that already sent answer bytes do not fail over.
- A calculated cost after same-model failover now uses the next connection's offer pricing
  (previously it kept the first connection's offer).
- A renewed plan window no longer keeps a stale `remaining = 0` in `plan_states`.
- Paid connections whose stored plan state is exhausted or limited are now ruled out by
  `choosing` as well as plan connections.
- Requests on stored connections are planned and held from the chosen offer's own limits,
  prices and abilities, including same-model connection failover and backup models. Omitted
  `max_tokens` uses the effective default output limit, selected offer evidence is recorded in
  the decision, and unknown or unusable offer facts fail closed. Same-model failover skips
  offers that cannot hold the request or exceed the cap and updates the ledger hold in one
  transaction.

### Verification run

New `apps/api/tests/test_integration_e2e.py` drives a real FastAPI app created by
`create_app` (real lifespan, routes, middleware, adapters) against a stand-in upstream for all
three request formats, all seven provider adapters, plan fallback, sticky conversations,
streaming, failover, plan-usage observation, legacy zero-connection routing and cross-workspace
isolation. Required targeted run: `134 passed` across `test_integration_e2e.py`,
`test_connection_serving.py`, `test_cost_fallback.py`, `test_receipt_usage_wiring.py`,
`test_plan_usage_integration.py`, `test_usage_and_leaving.py`, `test_step1.py` and
`test_step2.py`. An additional run across `test_offer_catalog.py`, `test_live.py`,
`test_adapter_registry.py`, `test_choosing_connections.py`, `test_offer_matching.py`,
`test_leaving_connections.py`, `test_one_trip.py`, `test_plan_usage.py`,
`test_connections.py`, `test_sources.py` and `test_google_source.py` gave `188 passed`.

### Remaining gaps

- `ConnectionService._route` leaves `Route.session` unset, so OpenCode Go/Zen generate a fresh
  `x-opencode-session` for each call rather than reusing one per conversation.
- `/v1/models` still lists the full router catalog, not the offer-backed view.
- The web pages for connecting accounts, showing plan usage and the auto-switch switch remain
  frontend work; the API routes exist.
- Live provider verification of direct adapters and plan usage endpoints still needs the
  provider keys listed in the earlier report below.

## Earlier status report — 2026-12-25 (foundation, before integration)

Checked on the merged `feat/connection-routing` branch (base commit `51d676e`) plus the
cross-cutting verifier fixes in this worktree. **The adapters, connection routing, offer
matching, plan usage, cost fallback, receipts and leaving cleanup are wired and pass the API's
automated checks. Live provider verification of the direct adapters is still pending.** The web
pages for connections are not built.

### Proven so far

- **Provider adapters and registry:** `adapter_openrouter.py`, `adapter_openai.py`,
  `adapter_anthropic.py`, `adapter_google.py`, `adapter_opencode_go.py`,
  `adapter_opencode_zen.py` and `adapter_vercel.py` are all registered in
  `adapters.ADAPTER_FACTORIES`, one factory per provider in `connections.PROVIDERS`.
  `adapter_for` selects the provider's own class and never falls back to another provider.
  `Calls._sender` dispatches each plan with a `Route` through this registry. Routes are built
  with the provider base URL from `connections.PROVIDERS`; `Route.api_key` is excluded from
  `repr`. Adapters cover format restrictions (Anthropic messages, Google/OpenCode Go/Zen chat,
  OpenAI chat/responses, OpenRouter all three, Vercel chat/responses), removal of OpenRouter-only
  `provider`/`plugins` fields, provider auth headers, certain-refusal versus uncertain-billing
  classification, streaming replies and per-provider `look_up`. OpenCode Go and Zen send
  `x-opencode-session`; OpenCode Go classifies plan-limit statuses.
- **Serving-path integration:** `generate.Answers` calls `ConnectionService.resolve` for each
  chosen model and carries the route, provider model spelling, offer pricing and connection
  attribution into the `Plan` and ledger attempt. For live-router requests (auto and named),
  `ConnectionService.catalog_for` supplies an `OfferCatalog` to `LiveRouter.with_offers`, so
  model choice only considers offers matched to cards and eligible for the request. Same-model
  connection failover keeps the model, updates the provider payload and offer pricing, and marks
  plan-to-paid fallback. An ongoing conversation stays on its sticky connection; a new
  conversation prefers a plan that has renewed.
- **Encrypted workspace connections:** `connections.py`, migration `0016_connections.sql` and
  `connection_routes.py`. Seven providers are supported. Keys are encrypted at rest with Fernet
  derived from `HEIMDALL_CONNECTION_SECRET` (at least 32 characters; when unset, creating
  connections and decrypting keys are refused with 503 `CONNECTIONS_UNAVAILABLE` and listing
  reports `available: false`), only the last four characters (`ending`) and metadata are shown,
  one connection per provider per workspace is allowed, and keys are decrypted only for server
  use (`secret_for`, `serving`, or the chosen lookup adapter). The signed-in routes are
  `/v1/workspaces/{workspace}/connections` (`GET`, `POST`, `PATCH`, `DELETE`) and
  `/v1/workspaces/{workspace}/connections/usage` (`GET`): every member can list and read usage;
  owners and admins can change; programs cannot use them.
- **Keyed model-list refresh:** `refresh.py` sends each provider's auth headers for keyed list
  reads, refuses cross-host redirects so keys are never sent elsewhere, never logs keys, and
  includes keyed sources only when their server keys are configured (`OPENAI_API_KEY`,
  `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` or `GOOGLE_API_KEY`). Reading keys from the encrypted
  workspace connections for this refresh is not wired yet.
- **Model/offer/connection choice:** `choosing.py` rules out disabled, refused, resting,
  used-up, unsupported, too-small, unprivate or auto-switch-off connections; prices paid
  connections with exact `Decimal` lines; and orders named connection, same conversation, plan
  renewing soonest, then cheapest paid-by-use. `auto_switch` defaults on and naming overrides
  it but not eligibility. Unknown plan renewals honour their backoff before a plan is probed
  again. `offer_matching.py` matches offers to cards only by exact identity proofs, requiring
  provider agreement and guarding variants/aliases/ambiguity. All seven readers record skipped
  entries with reasons; Vercel offers now carry chat and responses doors.
- **Plan usage:** `plan_usage.py`, `plan_routes.py` and migration `0017_plan_usage.sql` provide
  OpenCode Go usage, OpenRouter credits and OpenCode serving-usage parsers; OpenAI, Anthropic,
  OpenCode and OpenRouter error classifiers; explicit reset fields/headers only, never a guessed
  renewal (`Retry-After` is only a retry hint); unknown-renewal waits from 15 minutes doubling to
  8 hours (`HEIMDALL_PLAN_BACKOFF_START_S`, `HEIMDALL_PLAN_BACKOFF_FACTOR`,
  `HEIMDALL_PLAN_BACKOFF_CAP_S`); effective state clearing after `renews_at`; and `PlanUsageStore`
  (`record`, `record_refresh`, `request_probe`, `get`, `for_workspace`) with cascade deletion when
  a connection is removed. Background refresh uses an advisory lease and monotonic revision
  (migration `0025_plan_usage_probe.sql`), and `POST
/v1/workspaces/{workspace}/connections/{connection}/try-now` lets an owner/admin probe an
  unknown-renewal limit now without clearing it. The background `PlanUsageRefresher` is started
  and cancelled by the app lifespan, and the signed-in usage route reports safe shapes without
  keys, ciphertext or raw provider text.
- **Cost fallback:** `costs.py` (`price_from_model`, `price_from_offer`, `cost_of`) calculates
  exact nano-dollar costs from token counts for all three formats when a provider returns no
  dollar cost, using `Decimal`, rounding each component up, strict long-prompt thresholds and
  the input price for missing cache prices. Provider-reported costs, including zero, remain
  authoritative. Migration `0020_calculated_cost.sql` adds the `calculated` cost source and keeps
  the old settlement function arity through a default. `Calls._finish` settles calculated costs
  as `calculated` and reprices them with the offer after same-model failover.
- **Receipts and usage attribution:** migration `0018_attempt_connection.sql` snapshots
  `connection_id`, `connection_provider`, `connection_reason`, `connection_paid_by` and
  `connection_fallback` on each attempt, so history survives connection deletion. Receipts
  explain the connection and plan-exhausted fallback; usage supports `by=connection` with key
  and person filters and reports fallback request/cost totals. Legacy rows with no connection
  remain null and readable. Migration `0019_session_connection.sql` stores the conversation's
  connection.
- **Leaving cleanup:** `leaving._ERASE` removes `core.connections` (and `core.plan_usage` by
  cascade), and deleting an account clears `core.connections.created_by` while keeping the
  workspace's connection. The leaving tests pass.
- **Embedders and rerankers removed:** `Offer.Kind` has no `embedding` or `reranking`; all
  readers skip them with the reason `embedding and reranking models are not supported`;
  `scorecard.json` went from 770 to 708 cards (48 embeddings and 14 rerank removed);
  migration `0021_remove_embedding_rerank_offers.sql` removes previously stored offers and their
  `offer_changes` rows first so foreign keys do not block the cleanup. `pool.json` remains the
  five-model lab/fixed-rule table with only chat models.
- **Earlier live evidence (recorded 2026-12-24, not re-run in this verification):** four public
  connections were live-verified and stored exactly: OpenRouter 489, OpenCode Go 42, OpenCode Zen
  145, Vercel 575 offers (1,251 total). A real two-worker server completed a live task through
  Heimdall with `auto`, including two 429 fallbacks, and OpenCode Go answered directly with
  `OPENCODE_API_KEY` using `x-opencode-session`.
- **System checks (run 2026-12-25):** `.venv/bin/python -m pytest -q -m "not container"` gave
  `1197 passed, 26 deselected in 385.20s`; `.venv/bin/ruff check` and `ruff format --check` were
  clean; `.venv/bin/mypy` (strict) was clean on 152 source files. Targeted connection-routing
  tests (596 passed) include the new regression tests for Vercel doors, failover repricing,
  plan backoff in the chooser, migration 0021 cleanup, per-connection cost lookups and
  offer-backed model choice. The direct provider adapters and usage endpoints have
  mock-transport tests only; no live serving or usage check has been run for them in this
  verification.

### Not yet wired or verified

- Frontend pages in the web app for connecting accounts, showing plan usage and renewal, and
  showing the auto-switch switch with the documented wording.
- Live verification of the direct provider adapters and plan usage endpoints. Keys/access still
  needed: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, a Google AI Studio key
  (`GEMINI_API_KEY`/`GOOGLE_API_KEY`), a Vercel AI Gateway key, OpenCode Zen credit/access, and
  OpenRouter credits for paid model tests. An OpenCode Go live key is available. A deployment
  needs `HEIMDALL_CONNECTION_SECRET` (at least 32 characters) to use encrypted connections.
- Keyed refresh from stored encrypted connections (it currently uses the server environment keys
  above).
- Connection ordering and per-model disabling in the UI/API: `enabled` is per connection and the
  routes expose no reorder or per-model-off operation, although the design says a user can put
  connections in their own order or turn one off for a model.
- Some direct-provider readers still omit facts the chooser requires for every request:
  OpenAI offers have no context/output limits, Anthropic offers have input/output limits but no
  combined context window, and Anthropic/OpenAI offers have no prices (Google offers also have
  no prices but do provide context/output limits). The chooser therefore conservatively excludes
  OpenAI/Anthropic offers with `context_window_unknown`, while a known-limit offer with an
  unknown price is ranked after known-price paid connections; these providers need
  live-verified list data before they can serve normally.
- Cost lookups now go to the connection's own adapter: OpenRouter and Vercel implement
  `look_up`; OpenAI, Anthropic, Google AI Studio, OpenCode Go and OpenCode Zen have no lookup
  endpoint and return nothing. `Plan.route` uses `Route.session = None`; OpenCode sessions are
  generated per call unless supplied directly.
- Live refusal observations from `Calls.observe_refusal` pass only the status and a short
  reason; provider response headers/body (such as `Retry-After` or `resets_at`) are not carried
  through `ProviderRefused`, so automatic serving-path limit records use the unknown-renewal
  backoff. Direct `record_limit_observation` calls with headers/body do use the full classifiers.
