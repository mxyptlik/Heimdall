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
- `make_plan` still takes hold amounts and output limits from the catalog/pool model; the chosen
  offer is used for calculated cost and attribution, not for the worst-case hold. Same-model
  failover keeps the original hold amount.
- `/v1/models` still lists the full router catalog, not the offer-backed view.
- The web pages for connecting accounts, showing plan usage and the auto-switch switch remain
  frontend work; the API routes exist.
- Live provider verification of direct adapters and plan usage endpoints still needs the
  provider keys listed in the earlier report below.

## Earlier status report — 2026-12-25 (foundation, before integration)

Checked at `feat/connection-routing` commit `e679b24`. **The foundation and the routing logic
are built and unit-tested; the live request-serving path still runs through OpenRouter only.**
The per-provider adapters, chooser, offer matching, plan usage, cost fallback and
receipts/usage attribution are present on the branch. Wiring them into serving, the web pages
and live provider verification remain pending. Status below reflects this branch only; parallel
integration changes in other worktrees are not assumed.

### Proven so far

- **Cards and offers:** the schema (`offer.py`, `docs/model-schema.md`), `offer_card.as_card`,
  and seven provider readers (OpenRouter, OpenCode Go, OpenCode Zen, Anthropic, OpenAI, Google AI
  Studio, Vercel) are on the branch. `models.dev` is metadata only, used by `fill_gaps`, never
  stored as a provider connection.
- **Model lists and refresh (live check recorded 2026-12-24):** four public connections were
  live-verified and stored exactly: OpenRouter 489, OpenCode Go 42, OpenCode Zen 145, Vercel
  575 offers (1,251 total); every stored offer round-tripped its fields, and background refresh
  is wired hourly (`keep_offers`, `HEIMDALL_OFFER_INTERVAL_S`). Keyed refresh is wired for
  OpenAI, Anthropic and Google AI Studio when their server keys are set. Keyed readers are
  unit-tested but need API keys for live list reads.
- **Real workflow (recorded 2026-12-24):** a real two-worker server, real Postgres, real
  OpenRouter account and the OpenCode 1.3.4 agent completed a live task through Heimdall with
  `auto`: the free decision model read the task, Heimdall chose models, fell back twice on 429
  refusals, kept the conversation's model for the tool call, and recorded attempts, tokens and
  receipts. The total cost was $0 on free models. Paid GPT (`openai/gpt-6.2-sol`) was cleanly
  refused with 402 (no OpenRouter credits), `billed: no`.
- **Another real connection works directly (recorded 2026-12-24):** OpenCode Go with the
  existing `OPENCODE_API_KEY` returned real answers from `deepseek-v4.1-flash` and
  `claude-haiku-5-5` (plan billing `billing_source: go`), using `x-opencode-session`. It is not
  wired into Heimdall's dispatcher.
- **System checks:** the last recorded full non-container run before the new connection-routing
  modules was 648 passing tests; the branch adds separate test modules for each new module
  (`test_adapter_*.py`, `test_costs.py`, `test_choosing_connections.py`,
  `test_offer_matching.py`, `test_plan_usage.py`, `test_connections.py`,
  `test_keyed_refresh.py`, `test_receipt_connections.py`, `test_google_source.py`). A full-suite
  rerun for these modules is still to be recorded. The new direct adapters and plan usage
  endpoints have mock-transport tests only; no live serving or usage check has been run for
  them.

### Built on this branch

- **Provider adapters:** `adapter_openrouter.py`, `adapter_openai.py`, `adapter_anthropic.py`,
  `adapter_google.py`, `adapter_opencode_go.py`, `adapter_opencode_zen.py` and
  `adapter_vercel.py`. They cover each provider's formats, auth headers (`Authorization: Bearer`,
  Anthropic `x-api-key` / `anthropic-version`, Google `x-goog-api-key` / Bearer), refusal versus
  uncertain error classification, stream preservation, and removal of OpenRouter-only routing
  fields. OpenCode Go and Zen send `x-opencode-session`; OpenCode Go is chat-only and
  classifies plan-limit statuses. `adapters.py` is still a placeholder registry: `adapter_for`
  currently returns an `OpenRouter` wrapper with provider headers rather than selecting these
  adapter classes, and `app.py` still builds `OpenRouter` directly.
- **Cost fallback:** `costs.py` (`price_from_model`, `price_from_offer`, `cost_of`) calculates
  exact nano-dollar costs from token counts when a provider returns no dollar cost. It uses
  `Decimal`, rounds each component up, applies strict long-prompt thresholds, ignores
  non-standard price lines, falls back missing cache prices to the input price, and returns
  nothing when prices or token counts are unknown. It is not yet called by the adapters or the
  serving path.
- **Encrypted workspace connections:** `connections.py`, migration `0016_connections.sql` and
  `connection_routes.py`. Seven providers are supported. Keys are encrypted at rest with Fernet
  derived from `HEIMDALL_CONNECTION_SECRET` (at least 32 characters; when unset, creating
  connections and decrypting keys are refused with 503 `CONNECTIONS_UNAVAILABLE` and listing
  reports `available: false`), only the last four characters (`ending`) and metadata are shown,
  one connection per provider per workspace is allowed, keys are decrypted only for server use
  (`secret_for`, `serving`), and `auto_switch` defaults to on. The signed-in
  routes are `/v1/workspaces/{workspace}/connections` (`GET`, `POST`, `PATCH`,
  `DELETE`): every member can list; owners and admins can change; programs cannot use them.
- **Keyed refresh:** `refresh.py` sends each provider's auth headers for keyed list reads,
  refuses cross-host redirects so keys are never sent elsewhere, never logs keys, and includes
  keyed sources only when their keys are configured (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
  `GEMINI_API_KEY` or `GOOGLE_API_KEY`). Reading keys from the encrypted workspace connections
  themselves is not wired yet.
- **Connection chooser:** `choosing.py` is pure logic (no database, network, clock or
  randomness): `diagnose_connections`, `choose_connection`, `excluded_connections`,
  `failover_blocked_reason`, `failover_decision`, `failover_connection`, `as_new_conversation`
  and `price_for_request`. It rules out unusable connections (disabled, refused, resting,
  used-up plan, unsupported format, door, media, limits, tools, structured output or strict
  privacy), prices paid connections with exact `Decimal` lines, applies the order named
  connection → same conversation → plan renews soonest → cheapest paid-by-use, enforces
  `auto_switch` (default on; naming overrides it but not eligibility), and allows failover only
  for the same model, before answer bytes arrive and when certainly unbilled. It is not yet
  called by the serving path.
- **Offer matching guard:** `offer_matching.py` (`match_card`, `match_offer`, `group_offers`,
  `join_offers`) matches offers to cards only by exact identity proofs, requires provider
  agreement, guards variants and aliases, and returns no match for ambiguity or lookalikes. It
  keeps each offer's own facts intact and groups deterministically. It is not yet joined into
  the router's model choice.
- **Plan usage store and fetch:** `plan_usage.py` and migration `0017_plan_usage.sql` provide
  parsers and fetchers for OpenCode Go usage, OpenRouter credits and OpenCode serving usage;
  error classifiers for OpenAI, Anthropic, OpenCode and OpenRouter; explicit reset or
  `Retry-After` only, never a guessed renewal; growing waits from 30 seconds doubling to 1 hour
  when the renewal is unknown; effective state clearing after `renews_at`; and `PlanUsageStore`
  (`record`, `get`, `for_workspace`) with cascade deletion when a connection is removed. It is
  not yet exposed by API routes or called by serving or refresh.
- **Receipts and usage attribution:** migration `0018_attempt_connection.sql` and changes in
  `ledger.py`, `receipts.py`, `usage.py`, `calls.py` and `generate.py` snapshot
  `connection_id`, `connection_provider`, `connection_reason`, `connection_paid_by` and
  `connection_fallback` on each attempt, so history survives connection deletion. Receipts
  explain the connection and plan-exhausted fallback; usage supports `by=connection` (with key
  and person filters) and reports fallback request/cost totals; `Calls._fall_back` marks a
  plan-to-paid fallback. The serving path does not yet supply these from a live chooser, so
  attribution is recorded only when the request plan already carries it.
- **Leaving cleanup:** `core.plan_usage` rows are removed with their connection by
  `ON DELETE CASCADE` (tested), and `core.connections` cascades from `core.workspaces`.
  Explicit cleanup of the new tables in `leaving._ERASE`, and of `core.connections.created_by`
  on account deletion, is not present yet: `test_every_table_of_a_workspace_is_erased` and
  `test_every_mention_of_a_person_is_removed` currently fail on `core.connections` (run
  2026-12-25). The planned `database-leaving-fix` integration covers this.

### Not yet wired or verified

- Serving-path integration: replace the single `OpenRouter` provider with the adapter registry
  and per-provider adapters, call the connection chooser for each model, join matched offers
  into model selection, use the cost fallback, record plan usage and limit observations from
  real calls, and attach connection attribution to every attempt.
- Frontend pages in the web app for connecting accounts, showing plan usage and renewal, and
  showing the auto-switch switch with the documented wording.
- Full-system and live verification of the direct provider adapters and plan usage endpoints.
  Keys/access still needed: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, a Google AI Studio key
  (`GEMINI_API_KEY`/`GOOGLE_API_KEY`), a Vercel AI Gateway key, OpenCode Zen credit/access, and
  OpenRouter credits for paid model tests. An OpenCode Go live key is available. Also needed to
  use encrypted connections in a deployment: `HEIMDALL_CONNECTION_SECRET` (at least 32
  characters).
