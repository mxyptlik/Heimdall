# One model, many places to get it

Written 2026-12-24, from the user's request. Updated 2026-12-25 with the merged Task 3 status. It builds on the schema with cards and offers.

## What the user sees

Each model once. Behind it, the connections that can serve it. Nobody has to choose a connection. A page shows each connection with how much is used and when it renews, and an answer's receipt says which connection was used and why.

## How a connection is chosen

1. Rule out connections that cannot serve this request: refused, resting, used up, too small a window, a missing ability, or against the customer's privacy rule.
2. A model's cost is what it costs through its best remaining connection. The usual best-value rule then picks the model.
3. Among that model's connections, take the first that applies:
   - the one this conversation is on, because its cache is there. But a conversation on a paid one moves back to an eligible plan at the next request that does not answer a tool call;
   - a plan with allowance left, and of several the one that renews soonest, since what is unused is lost;
   - the cheapest one that is paid by use.
4. If it turns out to be used up, mark it until it renews and send the same request, for the same model, through the next one. Only before any of the answer has arrived, and only when the first call certainly cost nothing.

A user can put connections in their own order or turn one off for a model.

## How we know what is left

| Connection     | What it tells us                                                                                                                                                                                                                                                      |
| -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| OpenCode Go    | An endpoint gives the share used (`percent`) and renewal time (`resetsAt`) for the rolling 5-hour, weekly and monthly limits. Explicit reset values set `renews_at`                                                                                                   |
| OpenAI API key | An error when a limit is reached. Subscription sign-in with a ChatGPT plan is not supported (see "Subscriptions and provider accounts"). `Retry-After`/`Retry-After-Ms` is only a retry/wait hint for `next_check_at`; only an explicit reset header sets `renews_at` |
| Anthropic key  | An error. `retry-after` on a rate limit is only a retry/wait hint for `next_check_at`, not a renewal; Anthropic's explicit rate-limit reset headers can set `renews_at`. A spending limit has no reset                                                                |
| OpenRouter key | The credits endpoint gives credits used and left; no renewal time is documented. Errors may carry an explicit `metadata.resets_at`; `Retry-After` is only a retry/wait hint                                                                                           |

A pay-as-you-go connection that is out of money or past a spending limit still serves offers whose every price is zero; a rate limit stops them too, and a used-up plan serves nothing. Where the renewal time is unknown, try again now and then with growing waits (15 minutes, doubling up to 8 hours by default), and show "unknown", not a guess. `Retry-After` never becomes a renewal time: it schedules `next_check_at` with `renews_at = None`.

## Not the same thing twice

Offers of one model can differ in window, price, privacy and how it is run. Each keeps its own facts. Two offers count as one model only when they match the same card, so a wrong match would send a request to a different model. No match is safer.

A long-prompt price starts at the offer's threshold. On OpenRouter and Vercel a prompt of exactly that many input tokens already pays it. On other connections only a longer prompt does.

## When a plan runs out

Decided by the user on 2026-12-24: **switching to a paid connection is on by default.** Someone who connects a pay-as-you-go account means to use it.

- While connecting one, the page says so in plain words, with the switch beside it: "When your plan runs out, Heimdall carries on with this account, and you pay for what it uses. You can turn this off here or later in Settings."
- The switch belongs to each paid connection. When it is off, that connection is used only if the user names it.
- The spending cap always holds, switched on or not. With `HEIMDALL_OWN_KEY_SPEND=on`, calls on a workspace's own pay-as-you-go connections are held to the workspace's own limit instead, and calls on its plan connections to no money limit (see below).
- The usage page and the receipt show when a request went to a paid connection, and which connection it was. They say "A plan ran out" only with proof: the plan's usage figures show a limit used up, or its refusal said that money, credit or a spending limit was gone. A rate limit, an outage or a bare status is not proof, and every plan passed over as used up or resting must be proven. Otherwise they say only that the first connection could not serve the request. A move from one paid connection to another is never called a plan running out.
- When the plan renews, new conversations use it again, and one already on a paid connection moves back to it at its next safe point, even though the first request there reads the history uncached. It never moves back while a tool call is open, when a connection was named, or by changing the model. Where the renewal time is unknown, that request is also the probe: a refusal before any answer sends it on the paid connection again. A forced move (the connection is refused or used up) can still happen inside a tool loop. Parallel tool loops sharing one conversation may see a later step move.
- A provider's "no money" refusal (402, or a structured credit code) is never reported as a bad
  request; on the workspace's own account, backup models are still tried.
- Saving or reading routing choices warns (`NO_BACKUP_NOW`) when the pinned model, or a second
  model the choices allow, cannot be served now. Nothing is refused because of it.

## Spending on a workspace's own keys

Off unless `HEIMDALL_OWN_KEY_SPEND=on`. When on:

- A call on a stored connection does not count against the operator's cap. It counts against the workspace's own limit, which is one running total that never starts again. There is no limit until an owner or admin sets one (`PUT /v1/workspaces/{id}/own-key-limit`).
- **No money limit ever refuses, delays or slows a call on a plan connection** (decided by the owner on 2026-12-26), even while the plan charges the workspace's balance: not the workspace's own limit, not the API key's limit, not the operator's cap. So **a plan that charges your balance can take the total past the limit**, by any amount.
- When choosing a model automatically, money rules out no model that a plan would serve for this request; every other model must fit in what is left.
- Pay-as-you-go connections stop at the workspace's own limit and at the API key's limit, also after a switch from a plan, whether between requests, inside a conversation or as a backup.
- A call through a flat-fee plan is left out of both limits' totals only when the provider's reply says the plan covered it (OpenCode's `usage.opencode.billing_source` of `go`, `go-plus` or `free`). `balance`, `byok`, anything else, no word at all, or a cost that stays unknown all count, and so lower what is left for pay-as-you-go calls.

**What can still refuse a plan call:** a suspended workspace, a revoked, paused or expired API key, the limit on calls running at once, the limit on requests per minute, the workspace's connection and model rules, and the provider itself. None of these is a money limit.

**An older server during an update** applies the limits as it always did, so it can still refuse a plan call by the operator's cap or the key's limit. Its recount of a key's limit, and its own settling, leave covered calls in the key's stored total; newer servers take them off when they read it, so only the older server counts them.

- While a call runs, its whole hold counts.
- Receipts and usage records keep every cost.

**Turning it on.** Update every server with the switch off, then turn it on everywhere. The database keeps the totals right whichever server finishes a call. An old server still counts its own calls against the operator's cap, and shows the two together.

**A server with the switch off** does not record who paid, so a covered call that it finishes counts as money.

**Turning it off** is safe at any time: new calls count against the cap again, and what was already counted apart stays apart.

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
  error/usage-based limits are known: OpenAI API key limits are error-based, and Anthropic keys
  report `429` with `retry-after` for a rate limit and no reset time for a spend cap. For both,
  `Retry-After` (or `Retry-After-Ms`) is only a retry/wait hint that sets `next_check_at` while
  `renews_at` stays `None`; it never clears the limit or becomes a plan renewal. A renewal is
  set only by an explicit provider reset field or header (`x-ratelimit-reset`, Anthropic's
  `anthropic-ratelimit-*-reset` headers, or OpenRouter's `metadata.resets_at`). Without one,
  the limit keeps its unknown renewal and follows the growing backoff. OpenRouter credits come
  from `GET https://openrouter.ai/api/v1/credits`.

## Status report — 2026-12-25 (merged Task 3)

This is the merged Task 3 state on `task/t3-integration`: workstreams 1a–1d plus model identity
and key controls. It supersedes the earlier foundation report below. The connection-routing
migrations for this state are `0022_routing_policy.sql`, `0023_session_connections.sql`,
`0025_plan_usage_probe.sql`, `0026_session_connection_ticket.sql`,
`0027_session_pin_ticket.sql`, and `0028_session_task_ticket.sql`.

### Merged behavior

- **Request-serving path:** `Answers` resolves each chosen model through `ConnectionService`,
  which reads stored encrypted connections, stored offers matched by card identity, and stored
  plan snapshots, then asks `choosing` for the connection. `Plan` carries the ephemeral route,
  connection attribution and the chosen offer for pricing. `Calls` dispatches through
  `adapter_for`, applies the calculated-cost fallback when a provider reports tokens without a
  dollar cost, and marks plan-to-paid fallbacks. A workspace with no stored connections still
  uses the original environment-configured OpenRouter path.
- **1a — offer-backed holds:** requests on stored connections are planned and held from the
  chosen offer's own limits, prices and abilities, including same-model connection failover and
  backup models. Omitted `max_tokens` uses the effective default output limit, selected offer
  evidence is recorded in the decision, and unknown or unusable offer facts fail closed.
  Same-model failover skips offers that cannot hold the request or exceed the cap and updates
  the ledger hold in one transaction.
- **1b — plan usage and renewal:** `plan_usage.py`, `plan_routes.py`, migrations
  `0017_plan_usage.sql` and `0025_plan_usage_probe.sql`, and the background `PlanUsageRefresher`
  started and cancelled by the app lifespan. Unknown-renewal waits default to 15 minutes doubling
  to 8 hours (`HEIMDALL_PLAN_BACKOFF_START_S`, `HEIMDALL_PLAN_BACKOFF_FACTOR`,
  `HEIMDALL_PLAN_BACKOFF_CAP_S`); `POST
/v1/workspaces/{workspace}/connections/{connection}/try-now` is the manual bypass for a
  still-active unknown-renewal limit. Background writes are revision-checked, and a failed
  background refresh schedules its next check with the configured backoff without overwriting
  newer provider data: through CAS when a snapshot row exists, and through a per-refresher
  in-memory retry schedule when the first refresh fails before any row exists (cleared on
  success or connection removal), so a new failing connection is not retried every 60 seconds.
  That first-failure schedule is per process and per refresher instance, so each worker takes
  its own first retry before its entry exists; persisted snapshots still use database CAS.
  The connection cooldown is likewise per process: 30 seconds, or the refusal's `Retry-After`
  (429, 503 or 529; at most 600 seconds). When every connection that could serve a request is out
  only because of a 429, the answer is 429 `PROVIDER_BUSY` with the remaining wait as
  `Retry-After`. A model resting after an unclear 403 or 404 can get the same answer (see "Models
  a provider refused"); otherwise the answer is 503 `NO_SUITABLE_CONNECTION`. `try-now` evaluates the snapshot at the
  current time, so an expired stored renewal is treated as not limited (`NOT_LIMITED`) rather than
  `KNOWN_RESET_TIME`. `Retry-After` is only a retry hint (`next_check_at`, `renews_at = None`);
  only explicit provider reset fields/headers set `renews_at`. Live refusal observations now
  carry provider headers/body transiently on `ProviderRefused`, and `Calls.observe_refusal`
  forwards them to the classifier; they are never logged or stored raw.
- **1c — sticky conversation connections:** migrations `0023_session_connections.sql`,
  `0026_session_connection_ticket.sql`, `0027_session_pin_ticket.sql` and
  `0028_session_task_ticket.sql` store a conversation's connection in
  `core.session_connections` and its auto pin in `core.sessions`. Ticket and
  `written_by_request` ownership order pending writes, while the last committed connection and
  pin fields (model, effort, task and connection, plus committed `task_id`) stay separate from
  another request's pending row. A pending row is ignored as the committed baseline; rollback
  on refusal restores the committed values only if this request still owns the pending write,
  and stale or older requests cannot overwrite or erase a newer committed connection, pin or
  `task_id`. Both `auto` and named-model requests read and share this connection memory;
  named-model requests do not touch the auto model/effort/task pin in `core.sessions`.
  Conversations that open alike share that memory, so once the first answer is known a successful
  request also notes its connection for that answer, and that note is preferred.
  A conversation on another workspace's connection id never reaches that workspace's
  connection. A renewed plan is preferred for a new conversation; an ongoing conversation stays
  on its sticky connection, except that a paid one moves back to a plan at a safe point. Migration `0028_session_task_ticket.sql` backfills `committed_task_id`
  only for rows with `written_by_request IS NULL`; on an upgrade while a request is pending over
  a committed pin, that pending row's older committed task id was not stored elsewhere, so its
  `committed_task_id` stays NULL (the pending `task_id` is kept) and the old committed task
  identity is unrecoverable. This is a documented upgrade edge; no workflow is inferred for it.
  Committed session reads skip fresh pending rows. Age pruning never removes pending rows; a
  non-running owner's pending write is restored to its committed baseline or cleared. A surviving
  request's late confirmed success (or a live-owned uncertain settle that still owns its pending
  row) may still commit under ticket ordering, while a late non-success settle whose pending
  ownership was lost or swept preserves the restored baseline or deleted row. A successful settle
  whose serving connection was deleted falls back to the last committed live same-workspace
  connection without rechecking routing policy (or clears the connection and deletes the empty
  connection-memory row), keeping the request ticket as an ordering barrier.
- **1d — routing policy controls and identity/key controls:** migration
  `0022_routing_policy.sql` adds `pinned_model`, `connection_mode` (`any`, `prefer`, `only`)
  and ordered `connection_targets` (provider or provider group; `opencode` is the static
  group). New signed-in routes are `GET /v1/catalog/tree`,
  `GET /v1/workspaces/{workspace}/routing/options`,
  `GET /v1/workspaces/{workspace}/keys/options`, and
  `POST /v1/workspaces/{workspace}/connections/{connection}/try-now`. The connections list also
  returns `provider_groups`. Keys can narrow models and connection targets. Canonical model
  identity (`model_identity.py`) is used for saved selections and matching.
- **Also merged:** stored offers resolve only by proven card identity; same-model failover is
  attempted only for a certain pre-byte refusal; a calculated cost after failover uses the next
  connection's offer pricing; a renewed plan window clears a stale `remaining = 0` in
  `plan_states`; paid connections whose stored plan state is exhausted or limited are ruled out
  by `choosing` as well as plan connections.

### Verification

The integration tests in `apps/api/tests/test_integration_e2e.py` drive a real FastAPI app
created by `create_app` (real lifespan, routes, middleware, adapters) against a stand-in
upstream for all three request formats, all seven provider adapters, plan fallback, sticky
conversations, streaming, failover, plan-usage observation, legacy zero-connection routing and
cross-workspace isolation. The API suites pass with `ruff format --check`, `ruff check`,
`mypy` and `pytest -m "not container"`. Direct provider adapters and plan usage endpoints have
mock-transport tests only; no live serving or usage check has been run for them in the merged
state.

### Remaining gaps and deferred work

- **Direct-provider offers:** OpenAI, Anthropic and Google AI Studio lists are read only when the
  matching server key is configured. What their own lists leave out (prices; limits and abilities)
  is filled from model-prices.com and models.dev (`sources/fill.py`). A price is used only when
  both lists have it and roughly agree. An offer still without known limits and prices is not
  served. An OpenAI offer priced this way is served for Responses requests only.
- **Workspace model lists:** each connection's own list is read hourly with its own key
  (`HEIMDALL_WORKSPACE_LISTS`, on unless 0; off with offer refresh). A list read in the last seven
  days decides what that connection offers. A model only such a list shows is served and listed for
  that workspace alone, when named, pinned or chosen from its list; `auto` does not otherwise pick
  it. The shared keyed refresh still uses the server environment keys (`OPENAI_API_KEY`,
  `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`/`GOOGLE_API_KEY`). Migration `0036_connection_models.sql`.
- `/v1/models` lists, for a workspace with connections (or a connection policy), only the models
  its connections could serve: connections and models turned on, models their provider has not
  refused as unavailable, the connection policy, the workspace's and key's model rules, and offers
  with known limits and prices. Rate limits, used-up plans, rests and a
  request's size or tools do not change it. The list is format-agnostic: a model reachable in only
  one of the three request formats is listed.
- The web console sets the pinned model, the connection policy and a key's model and connection
  narrowing. It has no control for `try-now`.
- Live provider verification of direct adapters and plan usage endpoints still needs the
  provider keys listed in the earlier report below.

## Historical foundation report — 2026-12-25 (before the Task 3 merge)

Checked on the merged `feat/connection-routing` branch (base commit `51d676e`) plus the
cross-cutting verifier fixes in this worktree. **The adapters, connection routing, offer
matching, plan usage, cost fallback, receipts and leaving cleanup are wired and pass the API's
automated checks. Live provider verification of the direct adapters is still pending.** At that
time the web pages for connections were not built; the merged branch now has the connections and
plan-usage pages.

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
  plan-to-paid fallback. An ongoing conversation stays on its sticky connection (a paid one returns to a plan at a safe point); a new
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
  `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` or `GOOGLE_API_KEY`). Workspace keys are read separately (see "Workspace model lists" above).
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
  (migration `0025_plan_usage_probe.sql`), and failed refreshes back off whether or not a
  snapshot row already exists. `POST
/v1/workspaces/{workspace}/connections/{connection}/try-now` lets an owner/admin probe an
  unknown-renewal limit now without clearing it or attempts. The background `PlanUsageRefresher` is started
  and cancelled by the app lifespan, and the signed-in usage route reports safe shapes without
  keys, ciphertext or raw provider text.
- **Cost fallback:** `costs.py` (`price_from_model`, `price_from_offer`, `cost_of`) calculates
  exact nano-dollar costs from token counts for all three formats when a provider returns no
  dollar cost, using `Decimal`, rounding each component up, long-prompt thresholds (see "Not the
  same thing twice") and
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
- **System checks on the foundation state:** `ruff check`, `ruff format --check`, `mypy` and
  `pytest -m "not container"` were clean, including regression tests for Vercel doors, failover
  repricing, plan backoff in the chooser, migration 0021 cleanup, per-connection cost lookups
  and offer-backed model choice. The direct provider adapters and usage endpoints have
  mock-transport tests only; no live serving or usage check has been run for them.
- Cost lookups now go to the connection's own adapter: OpenRouter and Vercel implement
  `look_up`; OpenAI, Anthropic, Google AI Studio, OpenCode Go and OpenCode Zen have no lookup
  endpoint and return nothing. `Calls` gives `Route.session` a hash of the workspace, API key,
  connection and conversation, so OpenCode Go and Zen keep one `x-opencode-session` per
  conversation; a request with no conversation memory gets a new one per call.
- Live refusal observations now carry provider headers/body transiently on `ProviderRefused`
  (including `Retry-After` and explicit reset fields such as `resets_at`), and
  `Calls.observe_refusal` forwards them so automatic serving-path limit records use the full
  classifiers. Those values are never logged or stored raw; only the safe codes, kinds and
  computed renewal/backoff times are kept.

### Not yet wired or verified

- The web console has no control for `try-now`; routing policy and key narrowing controls are
  built.
- Live verification of the direct provider adapters and plan usage endpoints. Keys/access still
  needed: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, a Google AI Studio key
  (`GEMINI_API_KEY`/`GOOGLE_API_KEY`), a Vercel AI Gateway key, OpenCode Zen credit/access, and
  OpenRouter credits for paid model tests. An OpenCode Go live key is available. A deployment
  needs `HEIMDALL_CONNECTION_SECRET` (at least 32 characters) to use encrypted connections.
- Direct-provider gaps are filled from reference lists (see "Remaining gaps and deferred work"
  above); this has not been checked against a live provider.

## Connection reorder — 2026-12-25 (Task 5a)

This closes the connection reorder gap noted above. It uses the existing encrypted connection
table and `core.connections.position`; no schema migration is needed.

- **Endpoint and payload:** `PUT /v1/workspaces/{workspace}/connections/order` replaces the
  workspace's connection order in one request. The body must be
  `{"connection_ids": ["<connection-id>", "..."]}`: the full list of every connection id
  currently in the workspace, each exactly once, in the desired order. A partial list is not
  accepted. The response is `200` with `{"connections": [...]}` in the new order, using the same
  safe connection metadata as the list route.
- **Roles and access:** owners and admins may reorder (`MANAGES_PEOPLE`), with the same private
  route, sign-in, workspace isolation and suspended-workspace checks (`grants=True`, returning
  `403 WORKSPACE_SUSPENDED`) as adding, changing or deleting a connection. Ordinary members get
  `403 FORBIDDEN`; unauthenticated callers get `401 UNAUTHENTICATED`; non-members and unknown
  workspaces get `404 NOT_FOUND`. Programs cannot use these signed-in routes.
- **Refusal rules:** malformed UUIDs, non-list values, missing fields, wrong types and extra
  fields are refused by the existing request-shape validation (`400 INVALID_REQUEST`,
  `"The request is not in the expected form."`). Repeated ids and lists that omit a workspace
  connection are refused with `400 INVALID_REQUEST`. An unknown id or another workspace's
  connection id is refused with the generic `404 NOT_FOUND` (`"There is no such connection."`),
  never revealing which workspace owns it. An empty list succeeds only when the workspace has no
  connections.
- **Atomicity and concurrency:** validation and update run in one transaction with the workspace
  row locked, followed by locking the workspace's connection rows. A refused request changes no
  positions, and concurrent connection writes for the same workspace are serialized.
- **Outdated order (2026-12-26):** a client may add the order it was looking at to the query,
  as `?seen=<id>&seen=<id>`. If that is not the current order, including when a connection was
  added or removed since, the reply is `409 CONNECTION_ORDER_CHANGED` and nothing changes. The
  comparison is made under the workspace lock, so two requests made from the same order cannot
  both succeed. No schema change. Without `seen` the last write wins, as before; the console
  sends it, rereads the list on a refusal and shows the message. It is in the query rather than
  the body because an older server ignores an unknown query value but refuses an unknown body
  field; during a rolling deploy an older server therefore saves without the check.
- **Ordering semantics:** positions are saved as contiguous `0..n-1` values in the supplied
  order. `GET /v1/workspaces/{workspace}/connections` and `/connections/usage` return that order,
  and serving/plan reads keep using `ORDER BY position, created_at, id`. New connections still
  append at the end (`max(position) + 1`). The chooser already uses `position` to break ties
  after renewal time/cost and before connection id, so reordering changes which equal-priority
  connection is preferred without changing eligibility rules or sticky-conversation rules.

## Models a provider refused

When a provider clearly says a key cannot use a model, that model is not offered on that
connection for six hours, then tried again. The workspace's connection list
(`GET /v1/workspaces/{workspace}/connections`) shows these as `not_offered`, each with `model`
and `retry_at`, and the Connections page says the same in words. The provider's error text is
never shown.

A 403 or 404 that does not clearly say this rests only that model on that connection, for the
short cooldown (30 seconds). It is not listed in `not_offered`. When only such a rest stands in
the way, the request can get `429 PROVIDER_BUSY` with the wait in `Retry-After`.

A clear refusal is saved (migration `0037_connection_refusals.sql`), so it holds after a restart
and on every server, for shared models and for those only a workspace's own list shows. If saving
fails, only the server that saw it knows. The short rest is held in memory in each process, and a
resting model stays in `/v1/models`.

## Turning a model off on a connection (Task 5b)

A workspace can turn one model off on one connection. Migration
`0029_connection_models_off.sql` only adds the column `core.connections.models_off`; existing
rows start with nothing off.

- **Endpoint:** `PUT /v1/workspaces/{workspace}/connections/{connection}/models-off` with
  `{"model": "<model id>", "off": true}`; `false` turns it back on. The reply is the
  connection's safe metadata, whose `models_off` list (also in the connections list) says what
  is off. Repeating a request changes nothing.
- **Roles:** the same as adding or editing a connection: owners and admins, signed in, not in a
  suspended workspace. Another workspace's connection answers `404`.
- **Model identity:** the model is saved as the scorecard card's `model_id`, the identity
  routing matches offers by. An exact alias is resolved first; any other spelling, when turning
  off, answers `404 MODEL_NOT_FOUND`. A server using a hand-written table has no card list and
  accepts the name as given.
- **Effect:** that connection is never used for that model, whether chosen automatically, as a
  fallback or backup, by a sticky conversation, by the `Heimdall-Connection` header or by a
  routing policy target. Other connections still serve the model, and the connection still
  serves other models. With no connection left, `auto` skips the model and a request naming it
  gets `503 NO_SUITABLE_CONNECTION`; the server's own OpenRouter key is not used instead.
  It applies from the next connection choice; a call already sent is not stopped.
- **Hand-written table mode** (`HEIMDALL_POOL_FILE`): the switch is enforced, but `auto` does
  not skip to another table model; the request is refused with the `503`.
- **Removing it:** turning the model on restores the old behaviour. Removing the connection
  removes its switches. Nothing else (offers, sessions, history) is touched.
