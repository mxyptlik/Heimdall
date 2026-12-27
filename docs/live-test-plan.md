# Live test plan

**Run on 2026-12-27 on 482b9c1; results are in `test-library.md`.** The text below is the plan as approved.

Written 2026-12-27 against `888d3ab` and the cases in `test-library.md` (branch `task/bugfix-1`). **Nothing here has been run.** No live call is made until the owner has read this plan, `bugfix-1` is merged and the codespace has been restarted.

## Budget from 2026-12-27: USD 0 (replaces the money limits below)

The owner has no money for provider credit. No call that can be charged, and no request for credit.
After bugfix round 2 is merged, free calls only, through Heimdall, one try each:

- OpenRouter: a model whose listed price is 0, short reply, once streamed and once not.
- OpenCode Go: after its reset at 00:00 UTC on 2026-12-28, inside the existing plan, pay-as-you-go switch-over off.
- Google: free tier, one call at most.

If a free model is refused, record the reason and stop. Vercel AI Gateway, OpenCode Zen and the real judge
are **tested with stand-ins only, not verified live**.

## Limits

- At most $5 in all. **Stop at $4.50** (all live runs added up). This plan's worst case is **$0.014**.
- Stop this run at $0.10: that is the workspace cap, and a safety net only.
- Every call goes through a local Heimdall. Never call a provider directly (no curl, no SDK at a provider address).
- Made-up text only, short replies, no load or concurrency, no loops.
- Google: one generation, and nothing repeated.

## Calls, in order

Path: **P** = client -> local Heimdall `/v1/chat/completions` -> the named connection (`Heimdall-Connection` header) -> provider. **R** = Heimdall's own task reader or judge -> OpenRouter `/decisions` with the server key. **L** = Heimdall's own background read with the connection key (no generation).

Token figures are limits for the request we send (input / output). Worst cases are rounded up far above the list price.

| No. | TL case | Proves | Path | Provider, exact model | Max tokens | Worst case | Running total |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | TL-076 | Not streamed; receipt cost matches OpenRouter's | P | OpenRouter, `mistralai/mistral-nemo` | 300 / 64 | $0.001 | $0.001 |
| 2 | TL-076 | Streamed; cost settled once | P | OpenRouter, `mistralai/mistral-nemo` | 300 / 64 | $0.001 | $0.002 |
| 3 | TL-076 | Tool call comes back | P | OpenRouter, `openai/gpt-oss-20b` | 600 / 256 | $0.001 | $0.003 |
| 4 | TL-046, TL-185 | Real decision model returns a task kind; cost recorded | R (reader, set off by `auto` request A) | OpenRouter, `perplexity/pplx-decider-v1.2`, host Perplexity | 8,000 / 0 | $0.001 | $0.004 |
| 5 | TL-046, TL-185 | Request A itself is served with `auto` | P, `auto` | OpenRouter, `mistralai/mistral-nemo` or `openai/gpt-oss-20b` | 300 / 256 | $0.001 | $0.005 |
| 6 | TL-185 | Real judge; pinned host honoured; data collection deny; cost matches usage | R (judge, after request A) | OpenRouter, `perplexity/pplx-decider-v1.2`, host `perplexity` | 8,000 / 0 | $0.001 | $0.006 |
| 7 | TL-077 | Vercel serves; receipt cost recorded | P | Vercel AI Gateway, `openai/gpt-oss-20b` | 300 / 256 | $0.001 | $0.007 |
| 7a | TL-077 | Connected at OpenRouter and Vercel, no connection named: record which one Heimdall picks and why (receipt) | P | `openai/gpt-oss-20b` (OpenRouter or Vercel, Heimdall picks) | 300 / 256 | $0.001 | $0.008 |
| 7b | TL-077 | The picked connection paused, same request: the other one serves it; unpause afterwards | P | `openai/gpt-oss-20b` (the other of the two) | 300 / 256 | $0.001 | $0.009 |
| 8 | TL-080 | The account's models appear | L (happens when the connection is added) | Google AI Studio, model list | none | $0 | $0.009 |
| 9 | TL-079 | One streamed call; cost `calculated` from Google's token counts | P | Google AI Studio, `gemini-2.5-flash-lite` (`google/gemini-2.5-flash-lite` in Heimdall) | 200 / 32 | $0.001 | $0.010 |
| 10 | TL-081 | Bad key: list read refused (made-up key) | L | Google AI Studio, model list | none | $0 | $0.010 |
| 11 | TL-081 | Bad key: clear error, zero cost, key not logged | P (may be refused inside Heimdall with no call) | Google AI Studio, `gemini-2.5-flash-lite` | 200 / 32 | $0.001 | $0.011 |
| 12 | TL-082 | OpenCode Go serves; `billing_source` handled (**last block**) | P | OpenCode Go, `deepseek/deepseek-v4.1-flash` | 300 / 256 | $0.002 (plan allowance) | $0.013 |
| 13 | TL-082 | Plan usage: three windows with percent and reset | L | OpenCode Go, usage | none | $0 | $0.013 |
| 14 | TL-083 | OpenCode Zen serves; one `x-opencode-session` | P | OpenCode Zen, `openai/gpt-5-nano` | 300 / 256 | $0.001 | $0.014 |

Model calls: OpenRouter 6, Vercel 1, Google 2 at most (one is the refused bad key), OpenCode 2. Google also gets two list reads (8 and 10). OpenRouter, Vercel and OpenCode connections get one free list read each when added, and again hourly, so stop the server within the hour.

`gpt-oss-20b` and `gpt-5-nano` think before answering, hence 256 output tokens. An empty answer cut off at the limit still proves the connection; do not repeat it.

If a model in the table is not offered on a connection (`/v1/models`), take the cheapest short-reply model that connection does offer, keep the same limits and write down the change. For OpenCode Go and Zen this is likely to need checking.

## Prices, read 2026-12-27 (USD per million tokens, input / output)

| Model | Price | Source |
| --- | --- | --- |
| `mistralai/mistral-nemo` (OpenRouter) | $0.023-0.03 / $0.024-0.03 by host | https://openrouter.ai/mistralai/mistral-nemo |
| `openai/gpt-oss-20b` (OpenRouter) | $0.017-0.20 / $0.085-0.36 by host | https://openrouter.ai/openai/gpt-oss-20b |
| `perplexity/pplx-decider-v1.2` | $0.02 / $0 | https://openrouter.ai/perplexity/pplx-decider-v1.2 |
| `openai/gpt-oss-20b` (Vercel) | $0.03-0.17 / $0.14-0.36 by host | https://vercel.com/ai-gateway/models/gpt-oss-20b |
| `gemini-2.5-flash-lite` | $0.10 / $0.40 paid, free tier $0; no shutdown date | https://aistudio.google.com/docs/pricing, https://aistudio.google.com/docs/deprecations |
| OpenCode `gpt-5-nano` (Zen) | $0.05 / $0.40 | https://opencode.ai/docs/zen |
| OpenCode Go chat | No per-call price published; comes out of the monthly plan | https://opencode.ai/docs/go |

Zen's free models are not used: the page says they need the OpenCode client.

## Setup

1. Throwaway database on the local PostgreSQL 16: `createdb heimdall_live`; `dropdb heimdall_live` at the end.
2. Sign-in is needed to add connections. Use the made-up identity service from `system-tests/lib/harness.py` (test-scripts branches) as `HEIMDALL_OIDC_ISSUER`. **Do not** use the harness's server start or put `system-tests/lib/patch` on `PYTHONPATH`: it redirects every provider call to the stand-in. Do not set `HEIMDALL_PROVIDER_URL`.
3. Server environment (one worker, `127.0.0.1`), with `OPENROUTER_API_KEY` taken from the environment as it is:

```
HEIMDALL_DATABASE_URL=postgresql://.../heimdall_live
HEIMDALL_API_KEY, HEIMDALL_OPERATOR_KEY, HEIMDALL_CONNECTION_SECRET   random, made for this run
HEIMDALL_WORKSPACE_ID=live   HEIMDALL_CAP_USD=0.10
HEIMDALL_GOOGLE_CLIENT_ID, HEIMDALL_GOOGLE_CLIENT_SECRET, HEIMDALL_PUBLIC_URL, HEIMDALL_OIDC_ISSUER   the stand-in
HEIMDALL_TASK_READER=perplexity/pplx-decider-v1.2
HEIMDALL_TASK_READER_USD_PER_MILLION=0.02
HEIMDALL_JUDGE=on
HEIMDALL_JUDGE_MODEL=perplexity/pplx-decider-v1.2
HEIMDALL_JUDGE_USD_PER_MILLION=0.02
HEIMDALL_JUDGE_HOST=perplexity
HEIMDALL_JUDGE_PROVIDER_NAME=Perplexity
HEIMDALL_JUDGE_WORKSPACE_USD=0.01
HEIMDALL_JUDGE_SERVER_USD=0.02
HEIMDALL_JUDGE_SAMPLE=1
```

   Start it with `GOOGLE_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `VERCEL_GATEWAY_API_KEY` and `OPENCODE_API_KEY` removed from the server's environment (`env -u`), so Google gets no extra calls. No `.env` file.
4. Create one test workspace through the operator route with cap $0.10 (the safety net), sign in as its made-up owner, make one `call` key.
5. Add connections through `POST /v1/workspaces/{id}/connections`. A small script reads each key from the environment into the request body: never on a command line, never printed. Add **only OpenRouter** first. Add Vercel before line 7, Google before line 8, the made-up bad Google key (after removing the good connection) before line 10, OpenCode Go and Zen before line 12.
6. Lines 1-3: reader off for the workspace (`PUT .../routing/reader`), judge not yet on.
7. Lines 4-6: reader back to default; model list `mistralai/mistral-nemo` and `openai/gpt-oss-20b`; connection mode `any` (an `only openrouter` policy would also exclude the judge host and nothing would be judged); turn the judge on as owner (`PUT .../routing/judge`); send one made-up task with `auto` and `max_tokens` 256. Then turn the judge off and the reader off.
8. Each named call: `"model"`, `max_tokens` as in the table, `Heimdall-Connection`, one short made-up sentence.

### Judge and decision model settings on OpenRouter

- Judge calls are sent with `provider.only: ["perplexity"]`, `allow_fallbacks: false`, `data_collection: "deny"` and a price ceiling of $0.02 input, $0 output, $0 per request. These are fixed in code; only the host comes from `HEIMDALL_JUDGE_HOST`.
- Reader calls use the same price ceiling but `data_collection: "allow"` and no pinned host.
- OpenRouter's model page does not state Perplexity's data policy. If `deny` leaves no host, the call is refused without a charge. Record it and ask the owner; do not relax the setting.
- The host slug `perplexity` is inferred from the page's provider name. A wrong provider name in the reply stops the judge until restart.
- Heimdall posts to `/api/v1/decisions`; OpenRouter's reference documents `/api/alpha/decisions` (https://openrouter.ai/docs/api/api-reference/alphadecisions/submit-a-decisions-request.md). The lab's earlier recorded runs used the `/api/v1` base. Line 4 settles it: a 404 there is a bug to fix, not something to retry.

## Reading and recording cost

- After each P call, read `GET /v1/requests/{Heimdall-Request-Id}`: `cost`, `cost_source` (reported by the provider for OpenRouter and Vercel, `calculated` for Google), tokens, connection, state.
- Line 4's cost is the `task-reader` entry on request A's receipt. Line 6's is `judge_spend` in `GET /v1/workspaces/{id}/evidence`, with the verdict and host on the receipt.
- Check line 9 by hand: tokens times the price above.
- After each block read `GET /v1/usage`: `spent` is the running total and `held` must be 0.
- Add one row per call to the table in `test-library.md` (date, case, provider, model, cost, total), including failed calls that were charged. An unknown cost counts as the whole hold. Then tick the case with date and commit.
- The owner can compare with each provider's own usage page afterwards.

## If a call fails

- **No blind retries.** Read the reply's error code, the receipt and the server log first.
- Refused and certainly not billed (400, 401, 403, 404, 429): find the cause. At most one more try, only after something concrete was changed, and never for Google.
- Timeout, 5xx or unknown cost: treat as charged, count the hold, do not repeat.
- Plan used up (OpenCode): record it and leave the case unrun; do not press `try-now`.
- Stop the whole run if: a key or prompt appears in a log, a call reaches an unplanned model or provider, `held` stays above 0, or `spent` passes $0.05 (four times this plan).
- Afterwards stop the server, drop the database and delete the run's random secrets.
