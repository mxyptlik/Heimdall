# One model, many places to get it

Written 2026-12-24, from the user's request. A design, not built yet. It builds on the schema with cards and offers.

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

| Connection     | What it tells us                                                                                |
| -------------- | ----------------------------------------------------------------------------------------------- |
| OpenCode Go    | An endpoint gives the share used and the renewal time for the 5-hour, weekly and monthly limits |
| ChatGPT plan   | An error when a limit is reached. Its docs say not to work out a renewal time from that error   |
| Anthropic key  | An error, with how long to wait for a rate limit. None for a spending limit                     |
| OpenRouter key | To be checked                                                                                   |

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

## Status report — 2026-12-25

**This design is not built yet.** The branch `feat/connection-routing` exists from
`feat/friendlier-workspace` (at `0b12877`), pushed to GitHub, with no implementation commits yet.
The foundation it depends on is built and verified; the connection-routing layer itself is next.

### Proven so far

- **Cards and offers:** the schema (`offer.py`, `docs/model-schema.md`), `offer_card.as_card`, and
  six provider readers (OpenRouter, OpenCode Go, OpenCode Zen, Anthropic, OpenAI, Vercel) are on
  `feat/friendlier-workspace`. `models.dev` is metadata only, used by `fill_gaps`, never stored as
  a provider connection.
- **Model lists and refresh:** four public connections are live-verified and stored exactly:
  OpenRouter 489, OpenCode Go 42, OpenCode Zen 145, Vercel 575 offers (1,251 total); every stored
  offer round-tripped its fields, and background refresh is wired hourly (`keep_offers`,
  `HEIMDALL_OFFER_INTERVAL_S`). Anthropic and OpenAI readers are unit-tested but need API keys for
  live list reads (`x-api-key` / `Authorization: Bearer`).
- **Real workflow:** a real two-worker server, real Postgres, real OpenRouter account and the
  OpenCode 1.3.4 agent completed a live task through Heimdall with `auto`: the free decision model
  read the task, Heimdall chose models, fell back twice on 429 refusals, kept the conversation's
  model for the tool call, and recorded attempts, tokens and receipts. The total cost was $0 on
  free models. Paid GPT (`openai/gpt-6.2-sol`) was cleanly refused with 402 (no OpenRouter
  credits), `billed: no`.
- **Another real connection works directly:** OpenCode Go with the existing `OPENCODE_API_KEY`
  returned real answers from `deepseek-v4.1-flash` and `claude-haiku-5-5` (plan billing
  `billing_source: go`), using `x-opencode-session`. It is not wired into Heimdall's dispatcher.
- **System checks:** 648 non-container tests passed on the last full run before the OpenAI reader;
  the OpenAI addition passed its 34 source/card tests, ruff and strict mypy clean. Reader/card/
  refresh live checks pass, and a two-worker server stored 1,251 live offers with no error lines.

### Still to build for this design

- Provider adapters for serving: OpenAI, OpenCode Go, OpenCode Zen, Vercel, Anthropic (only
  OpenRouter dispatches requests today); keyed connection storage (encrypted) and keyed refresh.
- Matching an offer to a scorecard card (only a provisional id/canonical check exists; no
  wrong-match guard yet) and joining offers into the router's model choice.
- Connection choice: rule out unusable connections, cost through the best connection, preference
  order (sticky conversation → plan renewal soonest → cheapest paid), and failover only before
  answer bytes arrive when certainly unbilled.
- Plan usage/renewal tracking (OpenCode Go usage endpoint, OpenRouter credits, error-based limits),
  a per-paid-connection switch on by default with the documented message, and receipts/usage
  showing the connection used and why.
- Live verification for every provider; keys/access still needed: `OPENAI_API_KEY`,
  `ANTHROPIC_API_KEY`, Vercel AI Gateway key, OpenCode Zen credit/access, and OpenRouter credits
  for paid model tests. OpenCode Go key works.
