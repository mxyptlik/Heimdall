# Test library

Numbered cases for the whole system. Tick the box when a case passes; write the date and commit beside it.

## Modes

- `stand-in`: fake provider, identity service and mail server; no paid calls.
- `live (Google)`, `live (OpenRouter)`, `live (Vercel)`: a small check against the real provider, under the rules in "Live testing budget".
- `live-OpenCode`: real OpenCode, run last (out of usage for now).
- `CI`: container tests and the image build, run in the GitHub workflow `api.yml`.
- `needs owner`: needs something only the owner can give, such as real Google sign-in.

## Live testing budget

**From 2026-12-27 the live budget is USD 0** (owner): no chargeable call. Free calls only, one try each (see
`live-test-plan.md`). Vercel AI Gateway, OpenCode Zen and the real judge (TL-077 Vercel part, TL-083, TL-185):
**tested with stand-ins only, not verified live**. The amounts below are the earlier limits, kept as history.

- At most $5 in total across all providers. Stop at $4.50.
- Always through Heimdall, made-up text only, cheapest models, short replies, a small workspace cap.
- Google AI Studio: as few calls as possible, only what proves the connection works. No load tests, no repeats.
- Load and concurrency cases always use fake providers, never a real one.
- The real judge check (TL-185) may use OpenRouter inside the same $5.
- No live calls until the codespace has been restarted after the final merge. The OpenRouter and Vercel keys being added, like the Google one, are used only after that.

Add a row for every live case run, including failed calls that were charged.

| Date | Case | Provider | Model | Cost | Total |
| --- | --- | --- | --- | --- | --- |
| - | start | - | - | $0.00 | $0.00 |
| 2026-12-27 | TL-076 (line 1) | OpenRouter | mistralai/mistral-nemo | $0.00 | $0.00 |
| 2026-12-27 | TL-077 (line 7) | Vercel | openai/gpt-oss-20b | $0.00 | $0.00 |
| 2026-12-27 | TL-080 | Google | model list | $0.00 | $0.00 |
| 2026-12-27 | TL-079 | Google | gemini-2.5-flash-lite | $0.00 | $0.00 |
| 2026-12-27 | TL-081 | Google | model list and gemini-2.5-flash-lite, made-up key | $0.00 | $0.00 |
| 2026-12-27 | TL-082 | OpenCode Go | usage only | $0.00 | $0.00 |
| 2026-12-27 | TL-079 (on 8b76681) | Google | google/gemini-3.1-flash-lite | $0.0000105 (calculated) | $0.0000105 |

### Live run 2026-12-27 (plan `live-test-plan.md`, server code 482b9c1)

Total cost $0.000000; nothing held. No key value and no prompt in the server log.

| Line | Case | Provider | Model | Result and what was seen | Cost |
| --- | --- | --- | --- | --- | --- |
| 1 | TL-076 | OpenRouter | mistralai/mistral-nemo | fail: provider 402, shown as PROVIDER_REFUSED, not billed; connection then marked used up (account condition) | $0 |
| 2 | TL-076 | OpenRouter | mistralai/mistral-nemo | not run: blocked by line 1 | $0 |
| 3 | TL-076 | OpenRouter | openai/gpt-oss-20b | fail: refused inside Heimdall (connection_used_up), no provider call | $0 |
| 4 | TL-046, TL-185 | OpenRouter | perplexity/pplx-decider-v1.2 | not run: blocked by line 1 | $0 |
| 5 | TL-046, TL-185 | OpenRouter | auto | not run: blocked by line 1 | $0 |
| 6 | TL-185 | OpenRouter | perplexity/pplx-decider-v1.2 | not run: blocked by line 1 | $0 |
| 7 | TL-077 | Vercel | openai/gpt-oss-20b | fail: provider 403, the gateway wants a payment method on the account; PROVIDER_REJECTED, not billed | $0 |
| 7a | TL-077 | OpenRouter or Vercel | openai/gpt-oss-20b | not run: neither connection can serve (lines 1 and 7) | $0 |
| 7b | TL-077 | OpenRouter or Vercel | openai/gpt-oss-20b | not run: as 7a | $0 |
| 8 | TL-080 | Google | model list | pass: list read without error; the account's Gemini models in /v1/models | $0 |
| 9 | TL-079 | Google | gemini-2.5-flash-lite | fail: provider 404 although the model is in the account's list; PROVIDER_REFUSED, not billed; not repeated | $0 |
| 10 | TL-081 | Google | model list, made-up key | pass: list read refused (key_refused) | $0 |
| 11 | TL-081 | Google | gemini-2.5-flash-lite, made-up key | partial: refused inside Heimdall, zero cost, key not logged; the error says no offer through Google and does not name the bad key | $0 |
| 12 | TL-082 | OpenCode Go | deepseek/deepseek-v4.1-flash | not run: weekly plan window used up until 2026-12-28 00:00 UTC; refused inside Heimdall; try-now not pressed | $0 |
| 13 | TL-082 | OpenCode Go | usage | pass: three windows, each with percent and reset | $0 |
| 14 | TL-083 | OpenCode Zen | openai/gpt-5-nano | not run: no offer of this model through Zen (refused inside Heimdall); the substitute call was blocked by the test runner's permission check. Later substitute through Zen, qwen3.8-omni-flash: refused with 402 | $0 |

Seen on the way, not fixed:

- Line 9: Google's error message is kept neither in the reply nor in the log, so the cause of the 404 is unknown. The model is then rested for that workspace for some hours.
- Line 7: the provider's message is passed to the caller as it is, including a dashboard address that names the provider account.

## Common setup

Unless a case says otherwise: PostgreSQL 16, one server, workspace `W1` with cap $1, key `K1` (`call` access), an owner signed in, stand-in providers, and the request is a short `auto` chat request. "Receipt" is `GET /v1/requests/{id}`. "Nothing held" means the workspace's held amount is back to 0.

## Queued work

Cases marked (queued) need work not yet in the main line: the evidence report, list failures and `/v1/models` speed-up are on `task/next-combined-4`; the judge (with its Settings form) is on `task/judge-shadow`. Check their expected results against the merged code before running them.

## 1. Request formats and serving

### TL-001 OpenAI Chat, not streamed

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: POST `/v1/chat/completions` with `auto`.
- Expected: 200, OpenAI shape; `Heimdall-Request-Id`, `Heimdall-Model`, `Heimdall-Reason` headers; one succeeded request and attempt stored; nothing held.

### TL-002 OpenAI Responses

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: POST `/v1/responses`.
- Expected: 200 in Responses shape; same records.

### TL-003 Anthropic Messages

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: POST `/v1/messages`.
- Expected: 200 in Anthropic shape; errors on this path use the Anthropic error shape.

### TL-004 Streaming in all three formats

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Send `stream: true` to each path.
- Expected: Events arrive as the provider sends them and end with the format's end event; cost settled once.

### TL-005 Tool call round trip

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in returns a tool call, then text.
- Steps: Send the request, then the tool result, in each format.
- Expected: Tool-call ids and thinking blocks unchanged; same model and connection for both.

### TL-006 Images and files by link and inline

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: Send an image and a PDF in each format.
- Expected: Only models that read them are chosen; the hold covers the worst case; a named model that cannot is 400 `MODEL_CANNOT_READ_THIS`.

### TL-007 Request size limits

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Send 33 MB to a model path, 200 KB to a settings path, and over 300,000 items.
- Expected: 413 `REQUEST_TOO_LARGE` each time; no provider call; server memory returns to normal.

### TL-008 Slow request body

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Stop sending the body for 31 s.
- Expected: 408 `REQUEST_TOO_SLOW`; no provider call.

### TL-009 Unknown field

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Add an unknown field.
- Expected: 200; its name in `Heimdall-Ignored` and on the receipt.

### TL-010 Unsupported features

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Send `previous_response_id`; a provider tool alone; a provider tool beside a normal tool.
- Expected: First two refused with 400 naming the field; third succeeds with the provider tool left out.

### TL-011 Idempotency replay

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Send twice with one `Idempotency-Key`.
- Expected: One provider call; second reply has the same body and `Heimdall-Request-Id` with `Idempotency-Replayed: true`; `Heimdall-Model`, `Heimdall-Reason` and `Heimdall-Ignored` are not repeated; charged once.

### TL-012 Idempotency misuse

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stand-in answers slowly.
- Steps: Reuse a key while running; reuse it with another body; send a 201-character key.
- Expected: 409 `REQUEST_IN_PROGRESS`; 422 `IDEMPOTENCY_KEY_REUSED`; 400 `INVALID_REQUEST`.

### TL-013 Output limit default

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Omit the output limit; then set one.
- Expected: Default at most 32,000 tokens (or the offer's own); a given limit is passed on.

### TL-014 `/v1/models`

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Connections with some models off, refused and blocked.
- Steps: List with key `K1`.
- Expected: `auto` names first, then only models the key could be served; rate limits and rests do not change the list.

### TL-015 `/v1/models` after a change (queued models-cpu)

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: As above.
- Steps: Block a model, turn one off, remove a connection, narrow the key; list after each.
- Expected: Every change shows on the next call, on every worker; no other workspace's list changes.

### TL-016 `/v1/catalog` and tree

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Use `search`, `can`, `sort`, `offset`, `limit`; then `/v1/catalog/tree` signed in and signed out.
- Expected: Right filtering, `total` and `next`; the tree needs a sign-in.

### TL-017 Claude Code, Codex and OpenCode as agents

- Status: [ ]
- Mode: stand-in
- Setup: Agents set up as in the API README.
- Steps: Let each change a file, run a check and finish.
- Expected: Each completes; every call in the log under its key.

### TL-018 Health check

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: GET `/healthz` with the database up, then stopped.
- Expected: 200 `{"status":"ok"}` both times (it does not check the database).

## 2. Choosing a model and staying on it

### TL-019 Settings best, balanced, cheapest

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Fixed scorecard; no list.
- Steps: Set each setting and send the same task.
- Expected: Best takes the strongest; balanced a close cheaper one; cheapest the cheapest above the pass mark; receipt says why.

### TL-020 `auto:best`, `auto:balanced`, `auto:save`

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Workspace set to balanced.
- Steps: Send each name.
- Expected: Each overrides the workspace setting for that request only.

### TL-021 `Heimdall-Task` header

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Reader on.
- Steps: Send a listed task name, then `Bad Name!`.
- Expected: Listed: used, reader not called. Bad: 400 `INVALID_REQUEST`.

### TL-022 `Heimdall-Risk`

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Send none, `high`, and `low`.
- Expected: None: normal. `high`: strongest allowed. `low`: 400 `INVALID_REQUEST`.

### TL-023 Named model

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stand-in fails that model.
- Steps: Name the model.
- Expected: The error is returned; the model is never swapped.

### TL-024 Nothing reaches the pass mark

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: List only two weak models.
- Steps: Send a hard task.
- Expected: The strongest allowed is used; not refused.

### TL-025 No model can take it

- Status: [ ]
- Mode: stand-in
- Setup: List only text models.
- Steps: Send an image.
- Expected: 400 saying why; no hold, no provider call.

### TL-026 Effort levels

- Status: [ ]
- Mode: stand-in
- Setup: Models with several efforts.
- Steps: Send without effort, with each effort, and with an output limit under 8,000.
- Expected: Caller's effort is kept; long thinking avoided under 8,000; thinking budget lowered to fit.

### TL-027 Conversation stays on its model

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Named session.
- Steps: Send ten turns of one task.
- Expected: Same model and connection every turn.

### TL-028 New task in one conversation

- Status: [ ]
- Mode: stand-in
- Setup: Reader on.
- Steps: Change to a much harder task; then to an easier one once, then twice.
- Expected: Moves up at once if too weak; moves down only after the task is seen twice and the saving is large.

### TL-029 Move after an hour idle

- Status: [ ]
- Mode: stand-in
- Setup: Session last used over an hour ago (set in the database).
- Steps: Change prices so another model is best; send.
- Expected: It may move; reason on the receipt.

### TL-030 No move between tool call and result

- Status: [ ]
- Mode: stand-in
- Setup: Open tool call.
- Steps: Make another model cheaper; send the tool result.
- Expected: Same model, unless it cannot take the request or cannot be reached.

### TL-031 Unnamed conversations

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: No `Heimdall-Session`.
- Steps: Run two that open alike, then each body and header identifier in turn.
- Expected: Identifiers keep them apart; stored only as hashes.

### TL-032 Backup models

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stand-in refuses the chosen model before billing.
- Steps: Send `auto`, without and with keep-data-out-of-training.
- Expected: Up to 3 others tried (up to 10 with keep-data-out-of-training); reason `backup` and `instead_of` on the receipt; only the served one charged.

### TL-033 Pinned model on and off

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Pin a model, make it fail, then clear the pin.
- Expected: While pinned, always that model and no backup model (another connection serving the same model may still take over), `model_mode: pinned`; cleared, `auto` again.

### TL-034 My models and Never use

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Set a list, block one of it, save a list with fewer than two usable.
- Expected: Only listed, unblocked models serve, also named and backups; blocked wins; too few is refused.

### TL-035 Routing warnings

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: Save lists with no image model, no tool model, one company, similar prices.
- Expected: Saved, with the matching warning.

### TL-036 Keep data out of training on and off

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stand-in records the provider payload.
- Steps: Toggle and send `auto` and a named model without a private host.
- Expected: On: private-host restriction in the payload; named refused `NO_PRIVATE_HOST`; `auto` moves on. Off: no restriction.

### TL-037 Hand-written table (`HEIMDALL_POOL_FILE`) set and unset

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: A table file.
- Steps: Start with it; then with a workspace that has its own list.
- Expected: Table decides; start-up refused while any workspace has a list.

### TL-038 Score file off, on, broken

- Status: [ ]
- Mode: stand-in
- Setup: `HEIMDALL_SCORES_URL` unset, then a stand-in file, then a broken one.
- Steps: Observe picks.
- Expected: Unset: nothing fetched. Good file applied without restart. Broken file changes nothing.

## 3. Task reader (decision model)

### TL-039 Reader off

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: `HEIMDALL_TASK_READER` unset.
- Steps: Send requests.
- Expected: No decision call, no `task-reader` cost.

### TL-040 Reader on

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stand-in `/decisions`.
- Steps: Send a new task, a follow-up and a complaint.
- Expected: Receipt shows `new_task`, `task_before`, `uses_earlier_work`; cost held and settled as `task-reader`; no words stored.

### TL-041 Workspace reader choice: default, off, listed model

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Server has a reader and `HEIMDALL_TASK_READER_CHOICES`.
- Steps: Choose each on Settings and by `PUT .../routing/reader`.
- Expected: Each takes effect on the next request; `reader_choice` recorded; unlisted model refused; viewer and developer get 403.

### TL-042 Chosen reader later removed

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Workspace chose a model; restart without it.
- Steps: Send requests.
- Expected: Tasks not read until a new choice; requests still served.

### TL-043 Reader slow, unsure, broken, or with a per-request fee

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in variants.
- Steps: Send requests.
- Expected: Routing goes on without it; repeated faults pause it; fee-charging model refused; nothing left held.

### TL-044 Reader skipped

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Reader on.
- Steps: Send a tool result, and a request with `Heimdall-Task`.
- Expected: No decision call.

### TL-045 Reader context limit

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stand-in records input.
- Steps: Send a long history with tool output.
- Expected: At most 6,000 characters; no tool output.

### TL-046 Reader against a real decision model

- Status: [ ]
- Mode: stand-in, then live (OpenRouter)
- Setup: Stand-in `/decisions`.
- Steps: Send three made-up tasks of different kinds.
- Expected: The given kind is used each time; cost matches the stand-in's usage. Then one made-up task against the real decision model: a kind is returned and its cost recorded.

## 4. Connections and many providers

### TL-047 Add each of the seven providers

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: `HEIMDALL_CONNECTION_SECRET` set.
- Steps: Add OpenRouter, OpenAI, Anthropic, Google, OpenCode Go, OpenCode Zen, Vercel; send through each.
- Expected: 201; only last four characters shown; key encrypted in the database; request sent with that provider's headers and formats.

### TL-048 Connection secret unset

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: No secret.
- Steps: Open Connections; add one.
- Expected: `available: false`; 503 `CONNECTIONS_UNAVAILABLE`; nothing stored.

### TL-049 Duplicate and malformed connection

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: One OpenAI connection.
- Steps: Add another OpenAI; add with a 7-character key.
- Expected: 409 `CONNECTION_EXISTS`; 400 `INVALID_REQUEST`.

### TL-050 Same model at several providers

- Status: [ ]
- Mode: stand-in
- Setup: A model at two paid connections and one plan.
- Steps: Send `auto` and the model by name.
- Expected: Listed once; the plan first; of plans the soonest to renew; else the cheapest paid; receipt names connection and reason.

### TL-051 `Heimdall-Connection` header

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: As above.
- Steps: Name each connection, then another workspace's id.
- Expected: The named one is used; a foreign id is refused and never used.

### TL-052 Plan used up, known renewal

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Plan returns its limit error with a reset time; paid account for the same model.
- Steps: Send.
- Expected: Served by the paid one for the same model; marked until renewal; receipt says a plan ran out; charged once.

### TL-053 Plan used up, unknown renewal

- Status: [ ]
- Mode: stand-in
- Setup: Limit error with no reset time.
- Steps: Watch checks over time; press `try-now`.
- Expected: Renewal shown as unknown; waits 15 min doubling to 8 h; `try-now` probes without clearing attempts.

### TL-054 `try-now` refusals

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: One unlimited, one with a known future reset.
- Steps: Call `try-now` on each.
- Expected: 409 `NOT_LIMITED`; 409 `KNOWN_RESET_TIME`.

### TL-055 `Retry-After` is only a hint

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: 429 with `Retry-After`, no reset.
- Steps: Read the usage page.
- Expected: `renews_at` empty; next check scheduled.

### TL-056 Plan renews

- Status: [ ]
- Mode: stand-in
- Setup: Conversation moved to paid; plan renewed.
- Steps: Send the next turn outside and inside a tool loop.
- Expected: Moves back at the safe point only; new conversations use the plan.

### TL-057 Switch to paid on and off

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Used-up plan and a paid connection.
- Steps: Toggle the connection's auto switch; send `auto`, then name it.
- Expected: On: used. Off: not used unless named.

### TL-058 Connection enabled and disabled

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Two connections.
- Steps: Disable one and send; enable it.
- Expected: Disabled is never used, including by sticky conversations.

### TL-059 Model turned off on a connection

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Model at two connections.
- Steps: Turn it off on one, then both; turn off an unknown model; turn on again.
- Expected: Other serves; then `auto` skips it and naming gives 503 `NO_SUITABLE_CONNECTION` without falling back to the server key; unknown 404 `MODEL_NOT_FOUND`.

### TL-060 Reorder connections

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Three connections.
- Steps: Reorder by API and UI; send partial, repeated, foreign ids.
- Expected: Saved order; ties follow it; 400, 400, 404; a refused request changes nothing.

### TL-061 Reorder from an outdated order

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Two browsers.
- Steps: Both reorder from the same view.
- Expected: One succeeds; the other gets 409 `CONNECTION_ORDER_CHANGED` and rereads.

### TL-062 Policy any, prefer, only

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: OpenRouter, OpenCode Go and Zen.
- Steps: Set each mode with providers and the `opencode` group; clear targets.
- Expected: Prefer tries targets first; only never uses others; `any` clears targets; `any` with targets 400.

### TL-063 Provider down

- Status: [ ]
- Mode: stand-in
- Setup: Model at two connections; the first returns 500, times out, refuses the connection.
- Steps: Send, streamed and not.
- Expected: Certainly uncharged refusals move on; uncertain ones are not retried and the hold counts until looked up; the failing one rests briefly.

### TL-064 All connections rate limited

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Every connection returns 429, with a usable, a missing, a malformed and an expired `Retry-After`.
- Steps: Send.
- Expected: 429 `PROVIDER_BUSY`; `Retry-After` when a usable wait is known (at most 600 s from a provider), otherwise the header may be absent.

### TL-065 Bad key

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Connection key refused with 401.
- Steps: Send; view Connections.
- Expected: Another connection used if any, else a clear error without the provider's raw text; key never logged.

### TL-066 Provider out of money

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: 402 from the workspace's account.
- Steps: Send.
- Expected: Never reported as a bad request; backups tried.

### TL-067 Model refused by a key

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Clear 403/404 "cannot use this model".
- Steps: Send twice; restart; read the list.
- Expected: Model not offered on that connection for 6 h, shown in `not_offered`; survives restart and reaches other workers.

### TL-068 Unclear 403 or 404

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Bare 403.
- Steps: Send.
- Expected: 30 s rest only; not in `not_offered`.

### TL-069 `NO_BACKUP_NOW` warning

- Status: [ ]
- Mode: stand-in
- Setup: Pinned model with its one connection used up.
- Steps: Save or read routing.
- Expected: Warning shown; nothing refused for it.

### TL-070 Workspace model lists on and off

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in lists differ by key.
- Steps: Run with `HEIMDALL_WORKSPACE_LISTS` 1, then 0, then offer refresh 0.
- Expected: On: own-only models usable by name, pin or list, in that workspace only, never picked by `auto`. Off: no list reads.

### TL-071 Model list failures shown (queued list-failures)

- Status: [ ]
- Mode: stand-in
- Setup: List read fails: key refused, unreachable, bad reply, too large, unreadable key; then over 7 days old.
- Steps: View Connections as each role.
- Expected: Last read time, failure words and "out of date"; no provider text.

### TL-072 Bad or shrunken model list

- Status: [ ]
- Mode: stand-in
- Setup: List returns empty or half.
- Steps: Run three reads.
- Expected: Last good list kept until seen three times; unused after 7 days.

### TL-073 Offer refresh on and off

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: `HEIMDALL_OFFER_INTERVAL_S` 60, then 0, then 30.
- Steps: Start and watch.
- Expected: 60 refreshes; 0 turns off offers, plan usage and lists; 30 stops start-up.

### TL-074 Server maker keys set and unset

- Status: [ ]
- Mode: stand-in
- Setup: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, Google key.
- Steps: Refresh.
- Expected: Keyed lists read only when set; no key sent on a cross-host redirect or logged.

### TL-075 Legacy path with no connections

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Workspace without connections.
- Steps: Send.
- Expected: Served by the server's OpenRouter key.

### TL-076 OpenRouter serving and cost

- Status: [ ]
- Mode: stand-in, then live (OpenRouter)
- Setup: Stand-in OpenRouter connection.
- Steps: One streamed, one not, one tool call.
- Expected: 200; receipt cost matches the stand-in's reported cost. Then one short real call: 200 and the receipt cost matches OpenRouter's.

### TL-077 OpenAI, Anthropic and Vercel serving

- Status: [ ]
- Mode: stand-in; live (Vercel) for Vercel only
- Setup: One stand-in connection each.
- Steps: One small call in each format the adapter supports.
- Expected: 200; cost calculated or reported correctly. Then one short real Vercel call: 200 and the receipt cost recorded.

### TL-078 Failover between two providers

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Two stand-in connections; turn the model off on one.
- Steps: Send before and after.
- Expected: The other serves; receipts name each.

### TL-079 Live: Google serving

- Status: [ ]
- Mode: live (Google)
- Setup: Real Google connection, cap $0.10, cheapest model.
- Steps: One short streamed call, once. Other shapes and tool calls are covered by stand-in cases.
- Expected: 200; receipt cost, source `calculated`, matches Google's token counts and price.
- Reported by the manager: live call on 8b76681, google/gemini-3.1-flash-lite through Heimdall, PASS, cost 0.0000105 calculated. Left unticked: streaming and the token-count match were not reported.

### TL-080 Live: Google model list

- Status: [x] 2026-12-27, 482b9c1 (live)
- Mode: live (Google)
- Setup: As above.
- Steps: Wait for the list read; read Connections and `/v1/models`.
- Expected: The account's models appear.

### TL-081 Live: bad Google key

- Status: [ ]
- Mode: live (Google)
- Setup: A made-up key.
- Steps: Add and send.
- Expected: Clear error; zero cost; key not logged.

### TL-082 Live: OpenCode Go

- Status: [ ]
- Mode: live-OpenCode (leave last)
- Setup: Real plan key.
- Steps: Call; read plan usage.
- Expected: 200; `billing_source` handled; three windows with percent and reset.

### TL-083 Live: OpenCode Zen

- Status: [ ]
- Mode: live-OpenCode (leave last)
- Setup: Real key.
- Steps: Call one cheap model.
- Expected: 200; one `x-opencode-session` per conversation.

## 5. Money, caps and limits

### TL-084 Hold, then settle

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Common.
- Steps: Send and watch the balance.
- Expected: Worst case held, then replaced by real cost to the nano-dollar.

### TL-085 Workspace cap reached

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Cap too small for the next hold.
- Steps: Send.
- Expected: 402 `BUDGET_EXCEEDED`; no provider call; `spent` never above cap.

### TL-086 Budget held by running calls

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Room for one slow call.
- Steps: Send a second in a running conversation.
- Expected: 429 `BUDGET_BUSY`; no model move.

### TL-087 Two calls hit the cap together

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Room for exactly one hold; two workers.
- Steps: Send both at the same instant, 50 times.
- Expected: Exactly one succeeds, the other is refused (402 or 429); never over cap.

### TL-088 Two calls hit a key limit together

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Key limit with room for one.
- Steps: As above.
- Expected: Exactly one succeeds; the other 402 `KEY_LIMIT_EXCEEDED`.

### TL-089 Key limit periods

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Limits with none, day, week, month.
- Steps: Fill, then move the clock past the UTC boundary.
- Expected: Resets daily, Monday, monthly; "never" does not reset.

### TL-090 Requests per minute (server, workspace, key)

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Limit 5.
- Steps: Send 10 at once.
- Expected: 5 succeed, the rest 429 `TOO_MANY_REQUESTS` with `Retry-After`; next minute works.

### TL-091 Calls running at once

- Status: [ ]
- Mode: stand-in
- Setup: Limit 2, slow stand-in.
- Steps: Send 3 together.
- Expected: Third 429 `TOO_MANY_RUNNING` with `Retry-After`; slot freed after finish or crash, and when a stream is cancelled. A non-streamed call keeps its slot after the caller leaves, until the provider answers or times out (TL-140).

### TL-092 Unknown cost

- Status: [ ]
- Mode: stand-in
- Setup: Provider omits cost or the call times out.
- Steps: Send; later make the lookup answer.
- Expected: Whole hold counts as spent. Corrected only when a provider request id exists, the provider is OpenRouter or Vercel (or the call had no connection) and the lookup answers within 24 h; otherwise the hold stays spent.

### TL-093 Cost calculated from tokens

- Status: [ ]
- Mode: stand-in
- Setup: Direct adapter returns tokens only.
- Steps: Send, including cache tokens and a long prompt at the threshold.
- Expected: Source `calculated`, exact, rounded up per component.

### TL-094 Provider bills over the hold

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stand-in reports a higher cost.
- Steps: Send.
- Expected: Real cost recorded and logged.

### TL-095 Own-key spending off

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: `HEIMDALL_OWN_KEY_SPEND` unset.
- Steps: Send on own connections.
- Expected: Counts against the cap.

### TL-096 Own-key spending on, paid connection

- Status: [ ]
- Mode: stand-in
- Setup: On; own limit set.
- Steps: Send until full, also after a plan switch and as backup.
- Expected: Cap untouched; refused at the own limit and the key limit.

### TL-097 Own-key spending on, plan connection

- Status: [ ]
- Mode: stand-in
- Setup: On; every money limit exhausted.
- Steps: Send on a plan.
- Expected: Served; covered (`go`, `go-plus`, `free`) cost left out of totals; `balance` or unknown counted.

### TL-098 What may still stop a plan call

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: On; plan connection.
- Steps: Suspend; revoke, pause, expire the key; fill running and per-minute limits.
- Expected: Each refused.

### TL-099 Switch turned off again

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Amounts already counted apart.
- Steps: Restart with it off; send.
- Expected: New calls count against cap; old totals stay apart.

### TL-100 Own-key limit on the page

- Status: [ ]
- Mode: stand-in
- Setup: On, then off.
- Steps: Owner sets, changes, clears the limit; developer tries.
- Expected: Shown only when on; developer 403.

### TL-101 Operator sets caps and suspends

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: `HEIMDALL_OPERATOR_KEY` set, then unset.
- Steps: Create, cap and suspend a workspace; change the cap, rate and running limit of the environment workspace.
- Expected: Works with that key only; the environment workspace limits give 409 `SET_BY_ENVIRONMENT` (its status can change); unset: routes do not exist; wrong key refused.

## 6. Keys

### TL-102 Create and use

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Developer.
- Steps: Create a key.
- Expected: Shown once, `hdk_` prefix, only a hash stored; expires in 90 days; access `call`.

### TL-103 Mistyped, unknown, revoked, expired key

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: One of each.
- Steps: Call with each.
- Expected: 401 `UNAUTHENTICATED`; nothing stored.

### TL-104 Access call, read, full

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Three keys.
- Steps: Call a model; read the log, receipts, usage history.
- Expected: `call` sees its own only; `read` cannot call (403 `KEY_ONLY_READS`); `full` does both.

### TL-105 Pause and resume

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Key in use.
- Steps: Pause, call, resume.
- Expected: 403 `KEY_PAUSED`, then works.

### TL-106 Key model list

- Status: [ ]
- Mode: stand-in
- Setup: Workspace list and narrower key list.
- Steps: Call `auto` and a model outside it; then block all of the key's models.
- Expected: Only the key's models; outside 403 `MODEL_NOT_ALLOWED`; none left 403 `KEY_HAS_NO_MODEL`.

### TL-107 Key connection targets

- Status: [ ]
- Mode: stand-in
- Setup: Two providers.
- Steps: Narrow the key to one; send `connection_mode: prefer`.
- Expected: Only that one; 403 `KEY_HAS_NO_CONNECTION` when the workspace policy leaves none of the key's targets (a deleted connection is 503 `NO_SUITABLE_CONNECTION`); `prefer` 400.

### TL-108 Replace with grace 0 and 24 h

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Key with spend and a limit.
- Steps: Replace.
- Expected: New secret keeps limits, spend, log; old stops at once or after the grace.

### TL-109 Revoke while a call streams

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Slow stream.
- Steps: Revoke mid-stream.
- Expected: Stream finishes and is charged; next call 401; editing the key 409 `KEY_REVOKED`.

### TL-110 Change limits while calls run

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Ten running.
- Steps: Lower the limit, rate, models.
- Expected: Running ones finish; new ones obey the new values; nothing stuck held.

### TL-111 Server's own key and workspace

- Status: [ ]
- Mode: stand-in
- Setup: Environment workspace.
- Steps: Restart with a new `HEIMDALL_API_KEY`; try to delete the workspace from the site.
- Expected: Old key revoked at start; 409 `SET_BY_ENVIRONMENT`; suspension survives restart.

### TL-112 Key history

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Several changes.
- Steps: Read key events as owner and developer.
- Expected: Every change listed; developer 403.

## 7. Sign-in, people and roles

### TL-113 Sign-in off and on

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Google settings unset, then all three, then one missing.
- Steps: Start; `GET /auth/options`.
- Expected: Off reported; on works; partial stops start-up.

### TL-114 Invited person signs in

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stand-in identity service.
- Steps: Invite, sign in.
- Expected: Account and membership with the invited role; uninvited 403 `NOT_INVITED`; unverified 403 `EMAIL_NOT_VERIFIED`.

### TL-115 Sign-up off and on

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: `HEIMDALL_SIGN_UP_CAP_USD` unset, then 0.50.
- Steps: New address signs in; 101st in a day; same person after deleting.
- Expected: Off: refused. On: own workspace with that cap; addresses Google does not run refused; 429 `TOO_MANY_SIGN_UPS`; no second workspace within 30 days.

### TL-116 Session lifetime and sign-out

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Two browsers.
- Steps: Idle 2 h; age 12 h; sign in again; sign out everywhere.
- Expected: 401 after each, as the API README says.

### TL-117 Cross-site request

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Signed in.
- Steps: POST with a wrong `Origin`.
- Expected: 403 `WRONG_ORIGIN`; nothing changes.

### TL-118 Role matrix

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: One person per role.
- Steps: Try every `/v1/workspaces/{id}` route with each, a non-member and a program key.
- Expected: Matches the README role table; 403 `FORBIDDEN` for a role that may not; a developer acting on another person's key gets 404; keys cannot manage; non-members 404.

### TL-119 Owner rules

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: One owner, one admin.
- Steps: Admin invites or changes an owner; last owner demotes self or leaves.
- Expected: 403; 409 `LAST_OWNER`.

### TL-120 Two owners demote each other at once

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Exactly two owners.
- Steps: Send both together, 50 times.
- Expected: One owner always remains.

### TL-121 Invitations with and without mail

- Status: [ ]
- Mode: stand-in
- Setup: SMTP unset, then stand-in SMTP (587, 465, unencrypted).
- Steps: Invite, cancel, 51st in a day.
- Expected: Unset: link to pass on. Mail sent only encrypted; 429 `TOO_MANY_INVITATIONS`.

### TL-122 Remove a person while their keys are calling

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Developer with a running stream and open invitations.
- Steps: Remove them.
- Expected: Reply names revoked keys; new calls 401; stream finishes and is charged; their pages fail at once.

### TL-123 Change a role while they act

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Admin mid-session.
- Steps: Demote to viewer, then they save.
- Expected: 403; their keys stay; invitations they may no longer give are withdrawn.

### TL-124 Leave workspace

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Member.
- Steps: Leave.
- Expected: Access and keys gone; log rows remain.

### TL-125 Delete account

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Person in two workspaces.
- Steps: Delete while sole owner; then after naming another owner.
- Expected: Refused naming the workspace; then keys stop, logs remain.

### TL-126 Delete workspace

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Workspace with keys, connections, log, a running call.
- Steps: Owner types a wrong name, then the right one.
- Expected: Wrong: 400. Right: out of reach at once; rows erased after about 5 min (up to 25 h); no orphan rows in any table.

### TL-127 Suspend a workspace

- Status: [ ]
- Mode: stand-in
- Setup: Running stream.
- Steps: Suspend; call; add a connection, make and replace a key, invite; rename, set the own-key limit, change the decision model.
- Expected: Calls, new connections, keys and invitations refused 403 `WORKSPACE_SUSPENDED`; rename, own-key limit and decision model still save; the stream finishes.

### TL-128 Rename workspace

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Admin and viewer.
- Steps: Rename.
- Expected: Admin succeeds; viewer 403.

### TL-129 Real Google sign-in

- Status: [ ]
- Mode: needs owner
- Setup: Real OAuth client from the owner.
- Steps: Invite a test address, sign in, sign out.
- Expected: Works end to end.

### TL-130 Real mail delivery

- Status: [ ]
- Mode: needs owner
- Setup: SMTP service from the owner.
- Steps: Invite a test address.
- Expected: Mail arrives with a working link.

## 8. Several users at once and isolation

### TL-131 Two users change settings at once

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Two admins.
- Steps: Save routing from the same `version`.
- Expected: One saves, one 409 `CHANGED_MEANWHILE`; omitted fields are preserved.

### TL-132 Two people share one API key

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: One key, two clients, different conversations.
- Steps: Run 100 turns each in parallel.
- Expected: Conversations keep their own models and connections; spend equals the sum; limits apply to the total.

### TL-133 Several people in one workspace

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Four roles active together.
- Steps: Call and edit keys, models and connections concurrently.
- Expected: No 500; each change applied once; usage by person adds up.

### TL-134 Two workspaces side by side

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: `W1`, `W2` with different keys, rules and connections; same session name and first message.
- Steps: Run load on both.
- Expected: No shared pin, connection, plan state, spend or model; each charged to itself.

### TL-135 Cross-workspace ids

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Ids of `W1`'s requests, keys, members, connections.
- Steps: Use them from `W2` by key and by sign-in.
- Expected: 404 for ids in paths; a foreign id in `Heimdall-Connection` gives 403 `CONNECTION_NOT_ALLOWED`; nothing changes; no reply reveals the owner.

### TL-136 Same idempotency key in two workspaces

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: As above.
- Steps: Send the same key value.
- Expected: Two separate calls and replies.

### TL-137 Change connections while calls run

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Steady load on a connection.
- Steps: Add, disable, reorder, turn models off, delete it.
- Expected: Running calls finish and are charged, with their connection kept on the receipt; new calls follow the change; no 500; nothing held.

### TL-138 Change model rules while calls run

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Steady load with sticky conversations.
- Steps: Block the model in use; pin another.
- Expected: The next turn obeys; running calls finish.

## 9. Streaming, cancelling and restarts

### TL-139 Cancel a stream

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Slow stream.
- Steps: Close it mid-way.
- Expected: Provider call stopped; cost or hold recorded; slot freed.

### TL-140 Cancel a non-streamed call

- Status: [ ]
- Mode: stand-in
- Setup: Slow call.
- Steps: Close before anything is sent to the provider; then again after it is sent.
- Expected: Before: 499 `CANCELLED`, no generation, nothing charged. After: the call finishes and its cost is recorded.

### TL-141 Provider cuts a stream

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stand-in drops the connection.
- Steps: Stream.
- Expected: Ends with an error event, never looks complete; not retried.

### TL-142 Provider silent

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Short `HEIMDALL_PROVIDER_IDLE_S` and `_TIMEOUT_S`.
- Steps: Stall before the request is sent, before response headers, and mid-stream; streamed and not.
- Expected: Ends at the limit with a 502 or error event. Not yet sent (stream): the hold is released or the call moves to another connection. Possibly sent: the hold counts as spent.

### TL-143 Graceful stop

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Calls running.
- Steps: SIGTERM.
- Expected: The server waits up to 60 s for running calls (background work has a further short bound), then exits; finished calls are settled, any cut off are handled as in TL-144.

### TL-144 Hard kill

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Calls running.
- Steps: SIGKILL, restart.
- Expected: Unsettled holds become spent or are looked up; no stuck running slots; committed conversation pins kept.

### TL-145 State after restart

- Status: [ ]
- Mode: stand-in
- Setup: Refused model, plan limit, suspension, sessions.
- Steps: Restart.
- Expected: All kept; only short rests forgotten.

### TL-146 Several workers

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: `HEIMDALL_WORKERS=4`; also 0 and 65.
- Steps: Repeat the cap, rate and sticky cases.
- Expected: Limits hold across processes; invalid values stop start-up.

### TL-147 Bad settings stop start-up

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Each variable malformed in turn; short keys; equal keys; http provider URL.
- Steps: Start.
- Expected: Clear configuration error with no secret in it, naming the variable or the small group it belongs to. `http` is accepted only for a provider on this computer.

## 10. Database loss, update, backup

### TL-148 Database down before a call

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stop PostgreSQL.
- Steps: Send; restart it; send.
- Expected: 503 `LEDGER_UNAVAILABLE` or `DATABASE_UNAVAILABLE`; nothing sent to any provider; recovers without a server restart.

### TL-149 Database lost mid-call

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Slow call.
- Steps: Stop PostgreSQL, then let the reply end.
- Expected: No over-cap; hold settled or counted spent after recovery.

### TL-150 Database slow or connections exhausted

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Hold locks or fill the pool.
- Steps: Send load.
- Expected: 503 within a time limit, no hang; recovers.

### TL-151 Disk full in the database

- Status: [ ]
- Mode: stand-in
- Setup: Small volume.
- Steps: Fill, send, free.
- Expected: Refused without provider calls; clean recovery.

### TL-152 Migrations on empty and on old data

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Empty database; a copy at the previous release.
- Steps: Start two servers together.
- Expected: Applied once; old data intact; a changed applied migration stops start-up.

### TL-153 Rolling update

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Old and new server on one database under load.
- Steps: Replace one at a time.
- Expected: No 500; caps hold; old server tolerates new columns; own-key and reader-off behaviour only guaranteed once all are updated.

### TL-154 Roll back

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Newer schema.
- Steps: Run the previous version.
- Expected: Serves; no data lost.

### TL-155 Backup and restore

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Data with connections and spend.
- Steps: `pg_dump`, restore to a new database, start with the same settings.
- Expected: Keys, accounts, spend, limits, connections and log identical; calls work.

### TL-156 Restore with a wrong connection secret

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Restored data.
- Steps: Start with another secret and send.
- Expected: Connections unusable with a clear error; no crash; no ciphertext shown.

### TL-157 Container image build and smoke

- Status: [x] 2026-12-27, 482b9c1. Reported by the manager, not checked here: all GitHub jobs green on 482b9c1 in draft PR 11, including container tests and both image builds.
- Mode: CI
- Setup: `api.yml` run.
- Steps: Trigger the workflow; read the `image` job.
- Expected: Image builds; `/healthz` and migrations pass on an empty database.

### TL-158 Container tests and coding checks

- Status: [x] 2026-12-27, 482b9c1. Reported by the manager, not checked here: all GitHub jobs green on 482b9c1 in draft PR 11, including container tests and both image builds.
- Mode: CI
- Setup: `api.yml` run.
- Steps: Trigger the workflow; read the `api` job.
- Expected: All tests pass, including `container` ones; the coding container has no network.

### TL-159 Container user and stop time

- Status: [ ]
- Mode: CI
- Setup: Built image; the workflow does not check this by itself, so add a step if missing.
- Steps: Inspect the user; stop with 75 s grace while a call runs.
- Expected: Runs as uid 10001; healthy; the call finishes.

## 11. Log, receipts, outcomes and usage

### TL-160 Log content and filters

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Mixed traffic.
- Steps: `GET /v1/requests` with `key`, `state`, `model`, `since`, `before`, `limit`.
- Expected: Newest first, correct filters; never any prompt or answer.

### TL-161 Receipt

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Calls with `traceparent`, agent name, `User-Agent`.
- Steps: Read receipts.
- Expected: Models considered and excluded, reason, expected and real cost, tokens, connection; labels shown and never change picks.

### TL-162 Signs and results

- Status: [ ]
- Mode: stand-in
- Setup: Scripted conversations for each sign.
- Steps: Read receipts.
- Expected: `stuck`, `repeating`, `bad_call`, `cut_off`, `empty`, `complaint`, `error_came_back`, `outside_trouble` as the README defines; `no_trouble_seen` never counts as success.

### TL-163 Task log

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Multi-task conversation.
- Steps: `GET .../tasks`.
- Expected: Kinds, order, models, cost, result; no words.

### TL-164 Outcome report

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: A finished request.
- Steps: POST `tests`, `user`, `judge`; a bad source; another workspace's id.
- Expected: 204 for the three; 400; 404.

### TL-165 Usage totals

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Known traffic including unknown costs and reader calls.
- Steps: Signed in: history by day, week, month, year; by model, key, task, connection, person. With a program key: the same without person.
- Expected: Totals match the stored attempt costs, including own-key costs and unknown holds (so not necessarily the operator cap spend); `by=person` refused for keys; a `call` key sees only itself.

### TL-166 CSV export

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Key names beginning with `=`, with commas and quotes.
- Steps: Download.
- Expected: Latest 10,000 rows; opens safely; no formula runs.

### TL-167 No text or secrets anywhere

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Unique markers in prompts, answers and provider keys.
- Steps: Run all paths including errors; search database and logs.
- Expected: Found only in the stored idempotent reply (24 h).

## 12. Evidence report (queued)

### TL-168 Report contents

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Seeded requests, signs, outcomes, costs.
- Steps: `GET /v1/workspaces/{id}/evidence` for `week`, `month`, `quarter`.
- Expected: Counts, pass rate, 95% Wilson interval, cost per success, best model, trouble and complaint rates, `unknown`, `judge_reports` apart.

### TL-169 Minimum 30

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: 29, then 30 reports.
- Steps: Read.
- Expected: Under 30: rate, interval and cost null, `enough_data` false.

### TL-170 Counting caps

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: One key sends 100 successes; one conversation likewise.
- Steps: Read.
- Expected: At most 10 count per key and per conversation per bucket.

### TL-171 Caller-named kinds apart

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Requests with `Heimdall-Task`, some continued without it.
- Steps: Read.
- Expected: Listed under `caller_named`, never in `kinds`.

### TL-172 Report isolation and roles

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: `W1`, `W2` data.
- Steps: Read as each role, an outsider, a key.
- Expected: Members see only their own; outsider 404; key 401.

### TL-173 Report on big tables

- Status: [ ]
- Mode: stand-in
- Setup: 1,000,000 requests.
- Steps: Read with concurrent serving.
- Expected: Newest 20,000 only, `truncated` true; answer time and effect on serving recorded and acceptable (target under 2 s).

## 13. Judge (queued)

### TL-174 Off by default, and server switch

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Fake judge; fresh workspace; then no budget or settings; then kill switch.
- Steps: Send 200 requests each.
- Expected: Nothing sent to the judge.

### TL-175 Consent and roles

- Status: [ ]
- Mode: stand-in
- Setup: Each role.
- Steps: Turn judging on and off; turn on only the task reader.
- Expected: Owner and admin only, others 403; who and when recorded; reader consent does not enable it; the screen names model, host, what is sent and that the filter may miss things.

### TL-176 Call is pinned and private

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Fake judge records requests.
- Steps: Judge a sample.
- Expected: One pinned host, fallback off, data collection denied; no workspace, account or key ids and no answering model name sent.

### TL-177 Excluded host

- Status: [ ]
- Mode: stand-in
- Setup: Workspace or key connection policy without the judge host.
- Steps: Send.
- Expected: Nothing sent; skip reason counted.

### TL-178 Secrets removed and text never stored

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Markers: API keys, tokens, private key block.
- Steps: Judge, also with failures and a restart.
- Expected: Secrets absent from what is sent; no text in database or logs.

### TL-179 What is judged

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Sample 100%.
- Steps: `auto`, named model, tool-call reply, failed, truncated, oversize, caller-named kind.
- Expected: Only successful `auto`, reader-kind, final-text, in-size ones.

### TL-180 Sample and caps

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Default 5%.
- Steps: 2,000 requests over one key and conversation, then over many.
- Expected: About 5%; at most 10 per key and per conversation.

### TL-181 Judge money apart

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Small judge budgets; exhausted workspace cap.
- Steps: Judge, exceed budget, start a new month, make the judge fail or omit cost.
- Expected: Cap, key, own-key totals and running slots unchanged; over budget skips; hold settled or kept; budget resets monthly.

### TL-182 Judge never delays or changes picks

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Judge takes 60 s or is down.
- Steps: Send load; compare picks with judging off.
- Expected: Reply latency and picks unchanged; held text stays within its bound.

### TL-183 Verdicts in the report

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Fake answers yes, no, cannot_tell, probability 0.69, refusal.
- Steps: Read report and receipt.
- Expected: pass, fail, unsure, unsure, unsure; rate, interval, skips, spend; versions never mixed; receipt shows judge and host.

### TL-184 Old server deletes a workspace with judge rows

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Old server, new data.
- Steps: Delete on the old server.
- Expected: Succeeds; no rows left.

### TL-185 Real judge

- Status: [ ]
- Mode: stand-in, then live (OpenRouter)
- Setup: Fake judge first; then a real judge on OpenRouter, inside the live budget.
- Steps: Judge five made-up answers with the fake; with the real judge, as few short made-up answers as prove it works.
- Expected: Pinned host honoured; cost matches usage.

## 14. Screens in a real browser

### TL-186 Public pages

- Status: [ ]
- Mode: stand-in
- Setup: Web app built.
- Steps: Open `/`, `/product`, `/models`, `/setup`, `/self-host`, `/trust`, `/support`, `/changelog`, `/legal/*`.
- Expected: No console errors or dead links; claims match the server.

### TL-187 Docs pages and search

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: As above.
- Steps: Open `/docs`, guides, reference; search; copy a snippet.
- Expected: Renders; anchors and copy work.

### TL-188 Status page

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: Server up, then down.
- Steps: Open `/status`.
- Expected: Shows up, then not, on each visit.

### TL-189 Error pages

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: Any.
- Steps: Unknown address; server down on a workspace page.
- Expected: Not-found and recovery pages; no stack trace.

### TL-190 Sign-in, sign-out and workspace list

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: Stand-in identity.
- Steps: Open `/workspaces`, switch workspace, sign out.
- Expected: Only own workspaces; signed-out pages ask to sign in.

### TL-191 Overview

- Status: [ ]
- Mode: stand-in
- Setup: New and used workspace; own-key spending on and off.
- Steps: Open it per role.
- Expected: Get-started steps, spending, latest requests match the API.

### TL-192 Connect an agent

- Status: [ ]
- Mode: stand-in
- Setup: `HEIMDALL_AGENT_URL` set and unset.
- Steps: Pick each agent; copy.
- Expected: Correct snippet; the set address when given.

### TL-193 Keys list and key page

- Status: [ ]
- Mode: stand-in
- Setup: Each role.
- Steps: Create, limit, models, connections, expiry, pause, replace, revoke.
- Expected: Secret shown once; forbidden actions absent or refused; values persist after reload.

### TL-194 Models page

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: Admin and viewer.
- Steps: Setting, lists, pinned, connection policy and order, never-use, training toggle; two tabs save.
- Expected: Saved values survive reload; stale tab told; viewer cannot save.

### TL-195 Connections page

- Status: [ ]
- Mode: stand-in
- Setup: Each provider; plan and paid.
- Steps: Add with auto switch on and off, rename, disable, reorder, models off, remove.
- Expected: Plain warning about paying; usage, renewal or "unknown", ran-out, not-offered shown; key never displayed.

### TL-196 People page

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: Each role.
- Steps: Invite, change role, cancel, remove, leave.
- Expected: Matches role rules; revoked key names shown.

### TL-197 Requests list and detail

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: Over one page of traffic.
- Steps: Filter, page, open one, download CSV.
- Expected: Matches the API; connection and reason in words.

### TL-198 Usage page

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: Varied traffic; then none.
- Steps: Each period and split.
- Expected: Chart and table agree; empty message when none.

### TL-199 Settings and account pages

- Status: [ ]
- Mode: stand-in
- Setup: Owner.
- Steps: Rename, decision model, own-key limit, delete workspace, account usage, sign out everywhere, delete account.
- Expected: Each works, with confirmation where destructive.

### TL-200 Judge and evidence screens (queued)

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: As built.
- Steps: Turn judging on and off on the Settings page; read the evidence report (no screen for it: use the API).
- Expected: Wording and numbers as in sections 12 and 13; if there is no screen, note it.

### TL-201 Theme, narrow screen, keyboard, screen reader

- Status: [ ]
- Mode: stand-in
- Setup: All screens.
- Steps: Light and dark, 320 px, keyboard only, reduced motion.
- Expected: Readable, no sideways scroll, focus kept, controls named.

### TL-202 Double click and lost answer

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: Slow or dropped API.
- Steps: Click save twice; drop the reply.
- Expected: One change; a "No answer came back" message.

### TL-203 Hostile names

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: Workspace, key, connection named with HTML and very long text.
- Steps: View every screen and the invite mail.
- Expected: Shown as text; layout holds.

## 15. Speed, growth, load and security

### TL-204 Added latency

- Status: [ ]
- Mode: stand-in
- Setup: Instant stand-in; `apps/api/tests/speed.py`; quiet machine.
- Steps: Measure p50 and p95 with reader, connections and limits on and off.
- Expected: Recorded; no regression over 10% against the previous release.

### TL-205 Time to first byte when streaming

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in.
- Steps: Measure.
- Expected: Added delay recorded and stable.

### TL-206 Long conversations and large bodies

- Status: [ ]
- Mode: stand-in
- Setup: Up to 32 MB and 300,000 parts.
- Steps: Send while pinging small requests.
- Expected: Small requests not stalled.

### TL-207 Catalog refresh and `/v1/models` under load (queued models-cpu)

- Status: [ ]
- Mode: stand-in
- Setup: Large lists, refresh running.
- Steps: Load serving and listing.
- Expected: No stall spikes; listing uses little CPU when nothing changed.

### TL-208 Storage growth

- Status: [ ]
- Mode: stand-in
- Setup: 100,000 requests with sessions, tasks, offers, lists.
- Steps: Measure table and index size before and after pruning and 24 h.
- Expected: Bytes per request recorded; stored replies cleared after 24 h; sessions and offers do not grow without bound.

### TL-209 Memory growth

- Status: [ ]
- Mode: stand-in
- Setup: Steady load for 2 h.
- Steps: Watch resident memory, open connections, tasks.
- Expected: Levels off; returns near baseline when idle.

### TL-210 Processor use

- Status: [ ]
- Mode: stand-in
- Setup: Idle, then 10, 50, 200 concurrent.
- Steps: Record CPU per process.
- Expected: Near zero when idle; CPU per request recorded.

### TL-211 Load to breaking point

- Status: [ ]
- Mode: stand-in
- Setup: 1 and 4 workers.
- Steps: Double concurrency until errors.
- Expected: Degrades to 429 or 503, no 500, no over-cap, no lost holds; recovers without restart; breaking point recorded.

### TL-212 Crowd with provider failures

- Status: [ ]
- Mode: stand-in
- Setup: 200 users; models flap.
- Steps: `test_crowd.py` style run.
- Expected: Every request ends in success or a clear error; money adds up.

### TL-213 Database connections with many workers

- Status: [ ]
- Mode: stand-in
- Setup: 64 workers.
- Steps: Start and load.
- Expected: At most 10 per process; fails clearly if PostgreSQL's limit is passed.

### TL-214 Latency and small soak

- Status: [ ]
- Mode: stand-in
- Setup: Fake provider with a fixed delay, cap $0.50.
- Steps: 100 calls, some parallel.
- Expected: All accounted; added latency recorded.

### TL-215 Security headers and cookies

- Status: [ ]
- Mode: stand-in
- Setup: Server and web.
- Steps: Inspect replies.
- Expected: `nosniff` everywhere; `no-store` everywhere except `/v1/catalog`, which sends `public, max-age=300`; session cookie HttpOnly, and Secure on https.

### TL-216 Injection and server-side fetch

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Hostile ids and filters; image URLs; score and provider URLs.
- Steps: Send.
- Expected: No SQL error, no 500, no Heimdall request to internal addresses, no key sent elsewhere.

### TL-217 Guessing keys and sign-in abuse

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Many wrong keys; forged callback and state.
- Steps: Send.
- Expected: Wrong keys all 401; a callback missing state, code or ticket is 400 `INVALID_REQUEST`, a forged one is refused (`SIGN_IN_FAILED` 401); browsers get a 303 to the problem page; server stays responsive.

## 16. Overlaps: money, isolation and authorization

### TL-218 Idempotency key repeated by another API key (under check)

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Two `call` keys of different developers in `W1`.
- Steps: K1 completes a request; K2 repeats its exact body and idempotency key.
- Expected: K2 never receives K1's stored answer. Reading the code, replay is matched by workspace, not key; a separate failing test is checking this.

### TL-219 Identical first requests at the same instant

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Several workers.
- Steps: Send 50 identical first requests with one idempotency key together.
- Expected: One provider call and one charge; the others replay it or get 409 `REQUEST_IN_PROGRESS`.

### TL-220 Retry after uncertain billing

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stand-in accepts, then loses the reply.
- Steps: Restart, retry with the same idempotency key.
- Expected: 409 `OUTCOME_UNKNOWN` with `x-should-retry: false`; no second provider call.

### TL-221 Two calls hit the own-key limit together

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Own-key spending on; two paid connections and two keys; room for one hold.
- Steps: Send through both at once.
- Expected: One admitted, one refused; own-key totals right; operator part of the cap unchanged.

### TL-222 Two plans run out together, money for one fallback

- Status: [ ]
- Mode: stand-in
- Setup: Two used-up plans with paid fallback.
- Steps: Make both fail at the same moment.
- Expected: Only one paid fallback goes ahead; no leftover holds.

### TL-223 Key limit across midnight UTC

- Status: [ ]
- Mode: stand-in
- Setup: Daily key limit; slow call.
- Steps: Start before midnight, finish after; send another just after midnight.
- Expected: The open hold still counts; its cost lands once, in the period where the call ends.

### TL-224 Late cost correction after a period reset

- Status: [ ]
- Mode: stand-in
- Setup: Unknown cost yesterday; daily limit.
- Steps: Deliver the corrected cost today.
- Expected: Workspace total corrected once; the key's spending today unchanged.

### TL-225 Two workers look up the same unknown cost

- Status: [ ]
- Mode: stand-in
- Setup: OpenRouter or Vercel stand-in.
- Steps: Both workers get the lookup at once.
- Expected: Exactly one adjustment to workspace, key and own-key totals.

### TL-226 Developer against another developer's key

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Two developers in `W1`.
- Steps: Edit, replace and revoke each other's key by id; then as owner and admin.
- Expected: 404 for developers, on their own keys it works; owner and admin may manage both.

### TL-227 Key made while its maker is removed

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Developer creating or replacing a key.
- Steps: Race it against removal, in both orders.
- Expected: No usable key survives the removal.

### TL-228 Key stopped between admission and sending

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Slow task reader.
- Steps: Pause, revoke or expire the key after admission.
- Expected: No generation is sent; the reader cost is still recorded.

### TL-229 One workspace's refusals stay its own

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Two workspaces, same provider and model, own connections; several workers.
- Steps: Give `W1` a model refusal or quota error.
- Expected: `W2`'s models, plan and connection are unaffected.

### TL-230 Sticky state and a restricted key

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: A broad and a restricted key in `W1`.
- Steps: Start a named session with the broad key, continue it with the restricted one.
- Expected: The restricted key's model, connection and privacy limits always hold.

## 17. Overlaps: concurrent changes, failover and streaming

### TL-231 Overlapping turns in one conversation

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Two clients, one key, one session.
- Steps: Start turns that choose different models and connections; finish the newer first.
- Expected: The older finish does not overwrite the newer routing state; check the next turn and task log.

### TL-232 Older turn succeeds, newer one fails

- Status: [ ]
- Mode: stand-in
- Setup: As above.
- Steps: Fail or cancel the newer pending turn; repeat with a crash.
- Expected: The last committed state stays; after a refusal (nothing billed) the failed choice never becomes sticky; after an uncertain failure that may have been billed, such as a 500, it is kept (connection-routing.md, 1c); no pending writer remains.

### TL-233 Old and new secret at once

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Key replaced with a grace period (up to 168 h); one allowance and running slot left.
- Steps: Call with both; replace again before the grace ends.
- Expected: They share one key's limits; only the current and the immediately previous secret work.

### TL-234 Invitations to two workspaces, two sign-ins at once

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: One address invited to `W1` and `W2`.
- Steps: Complete two sign-ins together; repeat with one invitation cancelled.
- Expected: One account with the right memberships; a cancelled invitation is not accepted.

### TL-235 Invitation for an existing member

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Member with a pending invitation for another role.
- Steps: Sign in; repeat after 7 days.
- Expected: The existing role is not changed; an expired invitation grants nothing.

### TL-236 Rules tightened while a request is failing over

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Slow certain refusal, with backups.
- Steps: Block the backup, narrow the key or turn on no-training, then release the refusal.
- Expected: No later attempt goes anywhere newly forbidden.

### TL-237 Late list or plan read after re-adding a connection

- Status: [ ]
- Mode: stand-in
- Setup: Delayed model-list and plan reads.
- Steps: Delete the connection, add the provider with another key, release the old read.
- Expected: Nothing from the old read appears on the new connection.

### TL-238 Pinned model across two connections

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Same model on two connections, pinned.
- Steps: Refuse the first before billing; repeat naming it in `Heimdall-Connection`.
- Expected: The other serves the same model; a named connection is never switched.

### TL-239 Idempotency key after release and after expiry

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: No backup.
- Steps: Get an uncharged refusal, restore, retry the same key. Separately retry a success after 24 h.
- Expected: The released one runs again; the expired one is 409 `RESPONSE_EXPIRED` with no new charge.

### TL-240 Disconnect during stream opening

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Controllable handshake.
- Steps: Leave before the request is sent; then after sending, before headers.
- Expected: Unsent: hold released. Possibly sent: counted as cancelled with the hold spent. Slot freed both times.

### TL-241 Disconnect exactly at the final event

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stream with usage and end event.
- Steps: Disconnect around the last event many times.
- Expected: One final state and one charge; a complete answer is recorded as succeeded and replayable.

### TL-242 Client that stops reading

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Normal clients beside it.
- Steps: Stop reading without closing; measure the others (p50, p95, p99 time to first byte and completion).
- Expected: The blocked stream ends within the provider time limit; memory and slot recover; others stay responsive.

### TL-243 Broken or huge provider success

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Stand-in after HTTP 200.
- Steps: Truncated JSON, bad compression, a stream event over 32 MiB, a reply over 64 MiB.
- Expected: Bounded memory, clear error, no retry, hold counted as unknown cost.

### TL-244 `try-now` races

- Status: [ ]
- Mode: stand-in
- Setup: Unknown-renewal plan; several workers and admins.
- Steps: Press `try-now` while the scheduled check runs and a renewal is observed.
- Expected: No burst of probes, no old limit coming back, attempts count not reset.

## 18. Deployment, durability and shared load

### TL-245 Old and new server share a sticky conversation

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Mixed versions.
- Steps: New saves a connection, old moves it, new continues; repeat with overlap.
- Expected: The new server follows the later choice; no stale connection returns.

### TL-246 Plan runs out again, recorded by an old server

- Status: [ ]
- Mode: stand-in
- Setup: Mixed versions; plan renewed.
- Steps: Record a new run-out through the old server; then only update the retry schedule.
- Expected: The old run-out time is cleared for the new cycle and kept by schedule updates.

### TL-247 Migration 0033 on a busy ledger

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Database before 0033 with transactions holding the ledger tables.
- Steps: Start the new server; then release the locks and start again.
- Expected: Gives up after its bounded retries with a clear message, nothing half applied, no call harmed; the later start succeeds.

### TL-248 Old instance restarts with an old `HEIMDALL_API_KEY` (under check)

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Two instances during key rotation.
- Steps: Start one with the new key, restart the other with the old setting; try both keys and limits.
- Expected: The revoked key and old limits do not come back. Start-up applies the environment settings, so a separate failing test is checking this.

### TL-249 Evidence report under load

- Status: [ ]
- Mode: stand-in
- Setup: One worker, two workspaces, large data.
- Steps: Ask the same report twice at once, then another period and more workspaces; disconnect one waiter; measure the quiet workspace before, during and after.
- Expected: Same reports share one read; a second period for the workspace, or a third read, gets 429 `REPORT_BUSY` with `Retry-After`; generation and other waiters continue.

## 19. Features and settings

### TL-250 `GET /v1/usage`

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Spend and a hold; own-key spending on and off.
- Steps: Call with a key.
- Expected: `currency`, `cap`, `held`, `spent`, `remaining`, `key`; `own_key` only when own-key spending is on; numbers match the ledger.

### TL-251 Operator list, routing and decision model

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Operator key set.
- Steps: `GET /v1/operator/workspaces`; read and write `.../{id}/routing` and `/routing/reader`.
- Expected: Works with the operator key only; changes apply to that workspace only.

### TL-252 Model aliases

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Lists and restrictions using canonical ids.
- Steps: Call by short name (such as `gpt-5`) and by full id, allowed and not allowed.
- Expected: Same model and same restrictions either way; receipt records the alias; no fuzzy matching.

### TL-253 `x-api-key` and `Authorization`

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Two keys.
- Steps: Send each header, both with different keys, `bearer` in any case.
- Expected: Either header works; `x-api-key` wins when both are sent; a bad key there is 401.

### TL-254 Changing an outcome

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: A finished request; `call`, `full`, `read` keys.
- Steps: Report `tests` twice and `user` once, also at the same time; try each key.
- Expected: The later report of a source replaces it, other sources stay; `read` gets 403; a `call` key gets 404 for another key's request.

### TL-255 Evidence calculation (queued)

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Seeded data.
- Steps: Give both `tests` and `user`; mix signs and reports; use each period; more than 100 caller-named kinds.
- Expected: `tests` wins over `user`; signs and reports are capped separately; 7, 30 and 90 days; `caller_named_left_out` counts the rest.

### TL-256 Usage groups

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Over 100 groups; keys with no person.
- Steps: History by each split, with key and person filters together.
- Expected: 100 groups and `groups_left_out`; unassigned shown with no person; both filters apply; the Usage page says how many are not shown.

### TL-257 Total body deadline

- Status: [x] 2026-12-27, b5ae45a
- Mode: stand-in
- Setup: Client sending small pieces every few seconds.
- Steps: Keep sending past 600 s.
- Expected: 408 `REQUEST_TOO_SLOW`; no provider call.

### TL-258 Key expiry, grace and environment key

- Status: [ ]
- Mode: stand-in
- Setup: Owner.
- Steps: Make a never-expiring key, expiry 365 and 366 days, grace 168 and 169 h; edit the environment key.
- Expected: Valid values accepted, over the limit refused; environment key gives 409 `SET_BY_ENVIRONMENT`.

### TL-259 Plan back-off settings

- Status: [ ]
- Mode: stand-in
- Setup: `HEIMDALL_PLAN_BACKOFF_START_S`, `_FACTOR`, `_CAP_S` non-default and invalid.
- Steps: Watch checks, restart mid-schedule.
- Expected: Waits follow the settings and survive restart; invalid values stop start-up.

### TL-260 Score file cache

- Status: [ ]
- Mode: stand-in
- Setup: `HEIMDALL_SCORES_URL` and `HEIMDALL_SCORES_FILE`.
- Steps: Custom path; relative path or a directory; unwritable file; restart with a cache and the source down.
- Expected: Custom path used; bad path stops start-up; unwritable does not stop serving; the cached scores are used.

### TL-261 Address and build settings

- Status: [ ]
- Mode: stand-in
- Setup: `HEIMDALL_HOST`, `HEIMDALL_PORT`, `HEIMDALL_API_URL`, `HEIMDALL_SITE_URL`, `HEIMDALL_WEB_BUILD_DIR`.
- Steps: Build and start with non-default values.
- Expected: Server listens there; web pages and server-side calls reach it; site map and previews use the site address.

### TL-262 "Select all shown"

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: Models page and key form with several pages of models.
- Steps: Press it; fail a later page; cancel by changing the filter; tick by hand while loading.
- Expected: All shown get selected or a clear message; a cancelled load changes nothing; hand changes are kept.

### TL-263 Sign-in problem messages

- Status: [x] 2026-12-27, 05929c2 (screen group run)
- Mode: stand-in
- Setup: `/workspaces`.
- Steps: Cause a failed sign-out, unavailable identity service, recent sign-up and daily sign-up limit.
- Expected: Each shows its own message.

## Cases not fully run

As of 2026-12-27: stand-ins on server code 888d3ab, and the live run above on 482b9c1. 180 of 263 cases are ticked; 83 are not: 7 failing, 32 partly scripted, 44 not run. Scripts are in `system-tests/`. Backup cases need `pg_dump` and `pg_restore` 16 on `PATH` (unpacked from the PostgreSQL apt packages into `~/.local/pg16`, no sudo).

| Case | State | Reason | Needs |
| --- | --- | --- | --- |
| TL-005 | partly scripted | chat round trip passed; Responses, Messages and thinking blocks not scripted | script not written |
| TL-006 | partly scripted | inline image in chat passed; PDFs, links, other formats and the hold size not scripted | script not written |
| TL-017 | partly scripted | each agent got a short reply (system-tests/a/clients.py); changing a file and running a check not scripted | tools denied in this run |
| TL-025 | not run | named text-only model refused; `auto` with only text models not scripted | script not written |
| TL-026 | not run | effort kept and lowered; lowering a thinking budget not scripted | script not written |
| TL-028 | not run | not scripted: needs scripted reader answers per turn and a priced saving; covered in part by apps/api/tests/test_live.py | live call |
| TL-029 | not run | moved after being removed; a price change after an idle hour is not scripted | script not written |
| TL-030 | not run | not scripted: needs a way to change prices mid tool loop | script not written |
| TL-035 | partly scripted | one company, similar prices and no image model passed; NO_TOOLS not scripted | script not written |
| TL-038 | not run | not scripted: needs a signed or well-formed score file served to the server | script not written |
| TL-043 | partly scripted | broken and unreadable readers passed; slow, unsure and per-request fee not scripted | script not written |
| TL-046 | partly scripted | live part not run: OpenRouter refused payment (402) in the live run | provider credit |
| TL-050 | partly scripted | plan first then cheapest passed; two plans by renewal date not scripted | script not written |
| TL-053 | partly scripted | unknown renewal and try-now passed; the doubling waits need hours or a moved clock | script not written |
| TL-056 | partly scripted | moving back between turns passed; inside a tool loop not scripted | script not written |
| TL-063 | not run | an uncharged 503 moves on; time-outs and refused sockets not scripted | script not written |
| TL-069 | failing | product failure, see system-tests/a/FINDINGS.md (bugfix-1 has a fix, not run here) | product fix or decision |
| TL-070 | not run | not scripted: needs per-key stand-in model lists and waiting for the list reader; covered in part by apps/api/tests/test_model_listing.py | script not written |
| TL-071 | not run | not scripted: model list reader failures; see apps/api/tests/test_list_failures.py | script not written |
| TL-072 | not run | not scripted: three list reads are an hour apart at the shortest setting | script not written |
| TL-074 | partly scripted | set and unset passed alone (failed once inside the full file: timing of the restarted server); a cross-host redirect is not scripted | script not written |
| TL-076 | partly scripted | stand-in part passed; live call refused by OpenRouter (402, payment) | provider credit |
| TL-077 | partly scripted | stand-in part passed; live Vercel call refused (403, account needs a payment method) | account setup |
| TL-079 | partly scripted | live call passed on 8b76681 (google/gemini-3.1-flash-lite, cost calculated); not confirmed here that it was streamed and matched Google's token counts | confirm those two |
| TL-081 | partly scripted | list read refused and zero cost passed; the error to the caller does not name the bad key | product fix or decision |
| TL-082 | partly scripted | usage windows passed; no call, weekly plan window used up | plan reset |
| TL-083 | not run | planned model has no Zen offer; substitute qwen3.8-omni-flash refused with 402, cost 0 | provider credit |
| TL-091 | not run | finish and cancel free the slot; a crashed server's slot is not scripted | script not written |
| TL-092 | not run | whole hold counted; the later correction by lookup is not scripted | script not written |
| TL-093 | not run | plain tokens exact; cache tokens and the long-prompt threshold not scripted | script not written |
| TL-096 | partly scripted | own limit and key limit passed; after a plan switch and as backup not scripted | script not written |
| TL-097 | not run | plan served with no money left; covered/balance billing sources not scripted | script not written |
| TL-100 | partly scripted | API behaviour passed; what the page shows needs a browser | browser script |
| TL-106 | failing | product failure, see b/FINDINGS.md (bugfix-1 has a fix, not run here) | product fix or decision |
| TL-107 | failing | open: expected code differs, see b/FINDINGS.md | product fix or decision |
| TL-111 | partly scripted | deleting the environment workspace from the site: it has no site member | script not written |
| TL-121 | partly scripted | mail over TLS on 587 and 465: the stand-in mail server has no TLS | tool (TLS mail stand-in) |
| TL-127 | partly scripted | own-key limit while suspended: needs own-key spending on; see money cases | script not written |
| TL-129 | not run | needs owner: a real Google OAuth client | owner |
| TL-130 | not run | needs owner: a real mail service | owner |
| TL-140 | partly scripted | leaving before anything is sent needs a hook inside the server | server hook |
| TL-145 | partly scripted | refused model and plan limit across restart: see connection cases | script not written |
| TL-151 | not run | needs a database on a small volume of its own | tool (own disk volume) |
| TL-159 | not run | CI: needs Docker and a workflow step that is missing | CI |
| TL-162 | partly scripted | stuck, repeating, bad_call, complaint signs: scripted in apps/api tests | script not written |
| TL-173 | failing | took 4 to 5 s against a 2 s limit while a suite was running; needs a quiet machine | quiet machine |
| TL-175 | partly scripted | needs a browser: what the consent screen says | browser script |
| TL-177 | failing | product failure, see b/FINDINGS.md (bugfix-1 has a fix, not run here) | product fix or decision |
| TL-185 | not run | not run: OpenRouter refused payment (402) in the live run | provider credit |
| TL-186 | partly scripted | screen cases passed; the pages' claims must be read against the server | script not written |
| TL-191 | partly scripted | screen cases passed; own-key spending off not scripted | script not written |
| TL-192 | partly scripted | screen cases passed; only the snippet and address per agent | script not written |
| TL-193 | partly scripted | screen cases passed; models, connections, expiry, key limit and revoke in the dialogs not scripted | script not written |
| TL-195 | partly scripted | screen cases passed; auto switch, disable, reorder, models off, remove, plan and usage lines not scripted | script not written |
| TL-199 | partly scripted | screen cases passed; own-key spending off not scripted | script not written |
| TL-201 | partly scripted | screen cases passed; contrast and screen-reader wording not scripted | script not written |
| TL-204 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-205 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-206 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-207 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-208 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-209 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-210 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-211 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-212 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-213 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-214 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-215 | partly scripted | headers passed; the Secure cookie flag needs https | tool (https) |
| TL-222 | not run | needs two plan providers with usage stand-ins; see apps/api tests | script not written |
| TL-223 | not run | script not written: needs a moved clock across midnight UTC | script not written |
| TL-224 | not run | script not written: needs a stored unknown cost from yesterday and a delayed lookup | script not written |
| TL-225 | not run | script not written: needs two workers on a delayed cost lookup | script not written |
| TL-232 | failing | open: needs a decision, see b/FINDINGS.md | product fix or decision |
| TL-237 | not run | script not written: needs delayed list and plan reads | script not written |
| TL-244 | not run | script not written: needs several workers and a plan usage stand-in | script not written |
| TL-246 | not run | needs a plan provider's usage stand-in; covered by apps/api tests | script not written |
| TL-249 | not run | speed, load or growth: only smoke-run; needs a quiet machine with no suite running (manager runs it) | quiet machine |
| TL-258 | partly scripted | editing the environment key: it belongs to a workspace with no site member | script not written |
| TL-259 | not run | invalid values stop start-up; waits following the settings and a restart mid-schedule not scripted | script not written |
| TL-260 | not run | bad paths stop start-up and an unwritable one does not; custom path written and cache used with the source down need a well-formed score file | script not written |
| TL-261 | partly scripted | HEIMDALL_HOST and HEIMDALL_PORT passed; the website settings need a build | script not written |

## Early checks for mistakes already made

Quick command: see [builder-checklist.md](builder-checklist.md). The full cases above still run.

| Issue | Cause | Early check |
| --- | --- | --- |
| A migration backfill passed the 10 s statement limit on 400k rows and stalled older servers | A data change over a large table inside the migration | Every migration after 0040 is read for rewrites, backfills, indexes and scans; an old schema with rows is migrated and its rows and files must be unchanged |
| A pattern froze the event loop for 15 s | Quadratic backtracking on caller text | Every pattern in the server is run on hostile text with a linear bound. It found one more: the count of request parts (`guard._STRING`), fixed |
| One member could take all 10 database connections | Heavy reads without a bound | At most 4 lists or totals at once, 2 per workspace, the rest wait holding no connection; every GET route must be classed. Evidence keeps its own limit |
| Text kept or sent after a key was revoked; one key replaying another's answer | Stored answers looked up without the key | One place reads a stored answer; a revoked key gets 401 and the log, receipt and CSV never show the text (`test_keys.py`) |
| Timing tests failed only on a busy machine | Wall-clock limits | Pattern, lineup and selection limits count processor time. `test_reader.py` and `test_red_team.py` still use the clock: run them alone before calling a failure real |
| No `NO_BACKUP_NOW` when the pinned model's only plan was used up (TL-069) | The warning reused the model list, which ignores what passes by itself | `test_backup_warning.py` refuses one plan and reads the warning and the list |
| Blocking all of a key's models answered 400 as if the request were at fault (TL-106) | The key's list was narrowed by the workspace's list but not its blocks | `test_policy_serving.py` blocks them and expects 403 `KEY_HAS_NO_MODEL` |
| A judge sample dropped for an excluded host was not counted (TL-177) | The policy check returned before anything was recorded | `test_judge.py` checks the skip count for each excluding policy |
