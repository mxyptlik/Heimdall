# Test library

Numbered cases for the whole system. Tick the box when a case passes; write the date and commit beside it.

## Modes

- `stand-in`: fake provider, identity service and mail server; no paid calls.
- `live (Google)`: a real Google model, only through Heimdall, made-up text, the cheapest model, a small cap. Google is the only live provider for now.
- `live-OpenCode`: real OpenCode, run last (out of usage for now).
- `CI`: container tests and the image build, run in the GitHub workflow `api.yml`.
- `needs owner`: needs something only the owner can give, such as real Google sign-in.

## Common setup

Unless a case says otherwise: PostgreSQL 16, one server, workspace `W1` with cap $1, key `K1` (`call` access), an owner signed in, stand-in providers, and the request is a short `auto` chat request. "Receipt" is `GET /v1/requests/{id}`. "Nothing held" means the workspace's held amount is back to 0.

## Queued work

Cases marked (queued) need work not yet merged: `task/evidence-report`, `task/list-failures`, `task/models-cpu`, and the judge in `docs/design-outcome-judge.md` on `task/judge-design`. Check their expected results against the merged code before running them.

## 1. Request formats and serving

### TL-001 OpenAI Chat, not streamed

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: POST `/v1/chat/completions` with `auto`.
- Expected: 200, OpenAI shape; `Heimdall-Request-Id`, `Heimdall-Model`, `Heimdall-Reason` headers; one succeeded request and attempt stored; nothing held.

### TL-002 OpenAI Responses

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: POST `/v1/responses`.
- Expected: 200 in Responses shape; same records.

### TL-003 Anthropic Messages

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: POST `/v1/messages`.
- Expected: 200 in Anthropic shape; errors on this path use the Anthropic error shape.

### TL-004 Streaming in all three formats

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: Send 33 MB to a model path, 200 KB to a settings path, and over 300,000 items.
- Expected: 413 `REQUEST_TOO_LARGE` each time; no provider call; server memory returns to normal.

### TL-008 Slow request body

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: Stop sending the body for 31 s.
- Expected: 408 `REQUEST_TOO_SLOW`; no provider call.

### TL-009 Unknown field

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: Add an unknown field.
- Expected: 200; its name in `Heimdall-Ignored` and on the receipt.

### TL-010 Unsupported features

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: Send `previous_response_id`; a provider tool alone; a provider tool beside a normal tool.
- Expected: First two refused with 400 naming the field; third succeeds with the provider tool left out.

### TL-011 Idempotency replay

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: Send twice with one `Idempotency-Key`.
- Expected: One provider call; second reply identical with `Idempotency-Replayed: true`; charged once.

### TL-012 Idempotency misuse

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in answers slowly.
- Steps: Reuse a key while running; reuse it with another body; send a 201-character key.
- Expected: 409 `REQUEST_IN_PROGRESS`; 422 `IDEMPOTENCY_KEY_REUSED`; 400 `INVALID_REQUEST`.

### TL-013 Output limit default

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: Omit the output limit; then set one.
- Expected: Default at most 32,000 tokens (or the offer's own); a given limit is passed on.

### TL-014 `/v1/models`

- Status: [ ]
- Mode: stand-in
- Setup: Connections with some models off, refused and blocked.
- Steps: List with key `K1`.
- Expected: `auto` names first, then only models the key could be served; rate limits and rests do not change the list.

### TL-015 `/v1/models` after a change (queued models-cpu)

- Status: [ ]
- Mode: stand-in
- Setup: As above.
- Steps: Block a model, turn one off, remove a connection, narrow the key; list after each.
- Expected: Every change shows on the next call, on every worker; no other workspace's list changes.

### TL-016 `/v1/catalog` and tree

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: GET `/healthz` with the database up, then stopped.
- Expected: 200 `{"status":"ok"}` both times (it does not check the database).

## 2. Choosing a model and staying on it

### TL-019 Settings best, balanced, cheapest

- Status: [ ]
- Mode: stand-in
- Setup: Fixed scorecard; no list.
- Steps: Set each setting and send the same task.
- Expected: Best takes the strongest; balanced a close cheaper one; cheapest the cheapest above the pass mark; receipt says why.

### TL-020 `auto:best`, `auto:balanced`, `auto:save`

- Status: [ ]
- Mode: stand-in
- Setup: Workspace set to balanced.
- Steps: Send each name.
- Expected: Each overrides the workspace setting for that request only.

### TL-021 `Heimdall-Task` header

- Status: [ ]
- Mode: stand-in
- Setup: Reader on.
- Steps: Send a listed task name, then `Bad Name!`.
- Expected: Listed: used, reader not called. Bad: 400 `INVALID_REQUEST`.

### TL-022 `Heimdall-Risk`

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: Send none, `high`, and `low`.
- Expected: None: normal. `high`: strongest allowed. `low`: 400 `INVALID_REQUEST`.

### TL-023 Named model

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in fails that model.
- Steps: Name the model.
- Expected: The error is returned; the model is never swapped.

### TL-024 Nothing reaches the pass mark

- Status: [ ]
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

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: No `Heimdall-Session`.
- Steps: Run two that open alike, then each body and header identifier in turn.
- Expected: Identifiers keep them apart; stored only as hashes.

### TL-032 Backup models

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in refuses the chosen model before billing.
- Steps: Send `auto`.
- Expected: Up to three others tried; reason `backup` and `instead_of` on the receipt; only the served one charged.

### TL-033 Pinned model on and off

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: Pin a model, make it fail, then clear the pin.
- Expected: While pinned, always that model, no failover, `model_mode: pinned`; cleared, `auto` again.

### TL-034 My models and Never use

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in records the provider payload.
- Steps: Toggle and send `auto` and a named model without a private host.
- Expected: On: private-host restriction in the payload; named refused `NO_PRIVATE_HOST`; `auto` moves on. Off: no restriction.

### TL-037 Hand-written table (`HEIMDALL_POOL_FILE`) set and unset

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: `HEIMDALL_TASK_READER` unset.
- Steps: Send requests.
- Expected: No decision call, no `task-reader` cost.

### TL-040 Reader on

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in `/decisions`.
- Steps: Send a new task, a follow-up and a complaint.
- Expected: Receipt shows `new_task`, `task_before`, `uses_earlier_work`; cost held and settled as `task-reader`; no words stored.

### TL-041 Workspace reader choice: default, off, listed model

- Status: [ ]
- Mode: stand-in
- Setup: Server has a reader and `HEIMDALL_TASK_READER_CHOICES`.
- Steps: Choose each on Settings and by `PUT .../routing/reader`.
- Expected: Each takes effect on the next request; `reader_choice` recorded; unlisted model refused; viewer and developer get 403.

### TL-042 Chosen reader later removed

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Reader on.
- Steps: Send a tool result, and a request with `Heimdall-Task`.
- Expected: No decision call.

### TL-045 Reader context limit

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in records input.
- Steps: Send a long history with tool output.
- Expected: At most 6,000 characters; no tool output.

### TL-046 Reader against a real decision model

- Status: [ ]
- Mode: stand-in (fake provider; live later if an OpenRouter key is added)
- Setup: Stand-in `/decisions`.
- Steps: Send three made-up tasks of different kinds.
- Expected: The given kind is used each time; cost matches the stand-in's usage.

## 4. Connections and many providers

### TL-047 Add each of the seven providers

- Status: [ ]
- Mode: stand-in
- Setup: `HEIMDALL_CONNECTION_SECRET` set.
- Steps: Add OpenRouter, OpenAI, Anthropic, Google, OpenCode Go, OpenCode Zen, Vercel; send through each.
- Expected: 201; only last four characters shown; key encrypted in the database; request sent with that provider's headers and formats.

### TL-048 Connection secret unset

- Status: [ ]
- Mode: stand-in
- Setup: No secret.
- Steps: Open Connections; add one.
- Expected: `available: false`; 503 `CONNECTIONS_UNAVAILABLE`; nothing stored.

### TL-049 Duplicate and malformed connection

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: As above.
- Steps: Name each connection, then another workspace's id.
- Expected: The named one is used; a foreign id is refused and never used.

### TL-052 Plan used up, known renewal

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: One unlimited, one with a known future reset.
- Steps: Call `try-now` on each.
- Expected: 409 `NOT_LIMITED`; 409 `KNOWN_RESET_TIME`.

### TL-055 `Retry-After` is only a hint

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Used-up plan and a paid connection.
- Steps: Toggle the connection's auto switch; send `auto`, then name it.
- Expected: On: used. Off: not used unless named.

### TL-058 Connection enabled and disabled

- Status: [ ]
- Mode: stand-in
- Setup: Two connections.
- Steps: Disable one and send; enable it.
- Expected: Disabled is never used, including by sticky conversations.

### TL-059 Model turned off on a connection

- Status: [ ]
- Mode: stand-in
- Setup: Model at two connections.
- Steps: Turn it off on one, then both; turn off an unknown model; turn on again.
- Expected: Other serves; then `auto` skips it and naming gives 503 `NO_SUITABLE_CONNECTION` without falling back to the server key; unknown 404 `MODEL_NOT_FOUND`.

### TL-060 Reorder connections

- Status: [ ]
- Mode: stand-in
- Setup: Three connections.
- Steps: Reorder by API and UI; send partial, repeated, foreign ids.
- Expected: Saved order; ties follow it; 400, 400, 404; a refused request changes nothing.

### TL-061 Reorder from an outdated order

- Status: [ ]
- Mode: stand-in
- Setup: Two browsers.
- Steps: Both reorder from the same view.
- Expected: One succeeds; the other gets 409 `CONNECTION_ORDER_CHANGED` and rereads.

### TL-062 Policy any, prefer, only

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Every connection returns 429.
- Steps: Send.
- Expected: 429 `PROVIDER_BUSY` with `Retry-After`.

### TL-065 Bad key

- Status: [ ]
- Mode: stand-in
- Setup: Connection key refused with 401.
- Steps: Send; view Connections.
- Expected: Another connection used if any, else a clear error without the provider's raw text; key never logged.

### TL-066 Provider out of money

- Status: [ ]
- Mode: stand-in
- Setup: 402 from the workspace's account.
- Steps: Send.
- Expected: Never reported as a bad request; backups tried.

### TL-067 Model refused by a key

- Status: [ ]
- Mode: stand-in
- Setup: Clear 403/404 "cannot use this model".
- Steps: Send twice; restart; read the list.
- Expected: Model not offered on that connection for 6 h, shown in `not_offered`; survives restart and reaches other workers.

### TL-068 Unclear 403 or 404

- Status: [ ]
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

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Workspace without connections.
- Steps: Send.
- Expected: Served by the server's OpenRouter key.

### TL-076 OpenRouter serving and cost

- Status: [ ]
- Mode: stand-in (fake provider; live later if an OpenRouter key is added)
- Setup: Stand-in OpenRouter connection.
- Steps: One streamed, one not, one tool call.
- Expected: 200; receipt cost matches the stand-in's reported cost.

### TL-077 OpenAI, Anthropic and Vercel serving

- Status: [ ]
- Mode: stand-in (fake provider; live later if an OpenRouter key is added)
- Setup: One stand-in connection each.
- Steps: One small call in each format the adapter supports.
- Expected: 200; cost calculated or reported correctly.

### TL-078 Failover between two providers

- Status: [ ]
- Mode: stand-in (fake provider; live later if an OpenRouter key is added)
- Setup: Two stand-in connections; turn the model off on one.
- Steps: Send before and after.
- Expected: The other serves; receipts name each.

### TL-079 Live: Google serving

- Status: [ ]
- Mode: live (Google)
- Setup: Real Google connection, cap $0.50, cheapest model.
- Steps: One streamed, one not, one tool call.
- Expected: 200; receipt cost, source `calculated`, matches Google's token counts and price.

### TL-080 Live: Google model list

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Common.
- Steps: Send and watch the balance.
- Expected: Worst case held, then replaced by real cost to the nano-dollar.

### TL-085 Workspace cap reached

- Status: [ ]
- Mode: stand-in
- Setup: Cap too small for the next hold.
- Steps: Send.
- Expected: 402 `BUDGET_EXCEEDED`; no provider call; `spent` never above cap.

### TL-086 Budget held by running calls

- Status: [ ]
- Mode: stand-in
- Setup: Room for one slow call.
- Steps: Send a second in a running conversation.
- Expected: 429 `BUDGET_BUSY`; no model move.

### TL-087 Two calls hit the cap together

- Status: [ ]
- Mode: stand-in
- Setup: Room for exactly one hold; two workers.
- Steps: Send both at the same instant, 50 times.
- Expected: Exactly one succeeds, the other is refused (402 or 429); never over cap.

### TL-088 Two calls hit a key limit together

- Status: [ ]
- Mode: stand-in
- Setup: Key limit with room for one.
- Steps: As above.
- Expected: Exactly one succeeds; the other 402 `KEY_LIMIT_EXCEEDED`.

### TL-089 Key limit periods

- Status: [ ]
- Mode: stand-in
- Setup: Limits with none, day, week, month.
- Steps: Fill, then move the clock past the UTC boundary.
- Expected: Resets daily, Monday, monthly; "never" does not reset.

### TL-090 Requests per minute (server, workspace, key)

- Status: [ ]
- Mode: stand-in
- Setup: Limit 5.
- Steps: Send 10 at once.
- Expected: 5 succeed, the rest 429 `TOO_MANY_REQUESTS` with `Retry-After`; next minute works.

### TL-091 Calls running at once

- Status: [ ]
- Mode: stand-in
- Setup: Limit 2, slow stand-in.
- Steps: Send 3 together.
- Expected: Third 429 `TOO_MANY_RUNNING` with `Retry-After`; slot freed after finish, cancel or crash.

### TL-092 Unknown cost

- Status: [ ]
- Mode: stand-in
- Setup: Provider omits cost or the call times out.
- Steps: Send; later make the lookup answer.
- Expected: Whole hold counts as spent; corrected within 24 h.

### TL-093 Cost calculated from tokens

- Status: [ ]
- Mode: stand-in
- Setup: Direct adapter returns tokens only.
- Steps: Send, including cache tokens and a long prompt at the threshold.
- Expected: Source `calculated`, exact, rounded up per component.

### TL-094 Provider bills over the hold

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in reports a higher cost.
- Steps: Send.
- Expected: Real cost recorded and logged.

### TL-095 Own-key spending off

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: On; plan connection.
- Steps: Suspend; revoke, pause, expire the key; fill running and per-minute limits.
- Expected: Each refused.

### TL-099 Switch turned off again

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: `HEIMDALL_OPERATOR_KEY` set, then unset.
- Steps: Create, cap, suspend a workspace.
- Expected: Works with that key only; unset: routes do not exist; wrong key refused.

## 6. Keys

### TL-102 Create and use

- Status: [ ]
- Mode: stand-in
- Setup: Developer.
- Steps: Create a key.
- Expected: Shown once, `hdk_` prefix, only a hash stored; expires in 90 days; access `call`.

### TL-103 Mistyped, unknown, revoked, expired key

- Status: [ ]
- Mode: stand-in
- Setup: One of each.
- Steps: Call with each.
- Expected: 401 `UNAUTHENTICATED`; nothing stored.

### TL-104 Access call, read, full

- Status: [ ]
- Mode: stand-in
- Setup: Three keys.
- Steps: Call a model; read the log, receipts, usage history.
- Expected: `call` sees its own only; `read` cannot call (403 `KEY_ONLY_READS`); `full` does both.

### TL-105 Pause and resume

- Status: [ ]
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
- Expected: Only that one; none left 403 `KEY_HAS_NO_CONNECTION`; `prefer` 400.

### TL-108 Replace with grace 0 and 24 h

- Status: [ ]
- Mode: stand-in
- Setup: Key with spend and a limit.
- Steps: Replace.
- Expected: New secret keeps limits, spend, log; old stops at once or after the grace.

### TL-109 Revoke while a call streams

- Status: [ ]
- Mode: stand-in
- Setup: Slow stream.
- Steps: Revoke mid-stream.
- Expected: Stream finishes and is charged; next call 401; editing the key 409 `KEY_REVOKED`.

### TL-110 Change limits while calls run

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Several changes.
- Steps: Read key events as owner and developer.
- Expected: Every change listed; developer 403.

## 7. Sign-in, people and roles

### TL-113 Sign-in off and on

- Status: [ ]
- Mode: stand-in
- Setup: Google settings unset, then all three, then one missing.
- Steps: Start; `GET /auth/options`.
- Expected: Off reported; on works; partial stops start-up.

### TL-114 Invited person signs in

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in identity service.
- Steps: Invite, sign in.
- Expected: Account and membership with the invited role; uninvited 403 `NOT_INVITED`; unverified 403 `EMAIL_NOT_VERIFIED`.

### TL-115 Sign-up off and on

- Status: [ ]
- Mode: stand-in
- Setup: `HEIMDALL_SIGN_UP_CAP_USD` unset, then 0.50.
- Steps: New address signs in; 101st in a day; same person after deleting.
- Expected: Off: refused. On: own workspace with that cap; addresses Google does not run refused; 429 `TOO_MANY_SIGN_UPS`; no second workspace within 30 days.

### TL-116 Session lifetime and sign-out

- Status: [ ]
- Mode: stand-in
- Setup: Two browsers.
- Steps: Idle 2 h; age 12 h; sign in again; sign out everywhere.
- Expected: 401 after each, as the API README says.

### TL-117 Cross-site request

- Status: [ ]
- Mode: stand-in
- Setup: Signed in.
- Steps: POST with a wrong `Origin`.
- Expected: 403 `WRONG_ORIGIN`; nothing changes.

### TL-118 Role matrix

- Status: [ ]
- Mode: stand-in
- Setup: One person per role.
- Steps: Try every `/v1/workspaces/{id}` route with each, a non-member and a program key.
- Expected: Matches the README role table; 403 `FORBIDDEN`; keys cannot manage; non-members 404.

### TL-119 Owner rules

- Status: [ ]
- Mode: stand-in
- Setup: One owner, one admin.
- Steps: Admin invites or changes an owner; last owner demotes self or leaves.
- Expected: 403; 409 `LAST_OWNER`.

### TL-120 Two owners demote each other at once

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Developer with a running stream and open invitations.
- Steps: Remove them.
- Expected: Reply names revoked keys; new calls 401; stream finishes and is charged; their pages fail at once.

### TL-123 Change a role while they act

- Status: [ ]
- Mode: stand-in
- Setup: Admin mid-session.
- Steps: Demote to viewer, then they save.
- Expected: 403; their keys stay; invitations they may no longer give are withdrawn.

### TL-124 Leave workspace

- Status: [ ]
- Mode: stand-in
- Setup: Member.
- Steps: Leave.
- Expected: Access and keys gone; log rows remain.

### TL-125 Delete account

- Status: [ ]
- Mode: stand-in
- Setup: Person in two workspaces.
- Steps: Delete while sole owner; then after naming another owner.
- Expected: Refused naming the workspace; then keys stop, logs remain.

### TL-126 Delete workspace

- Status: [ ]
- Mode: stand-in
- Setup: Workspace with keys, connections, log, a running call.
- Steps: Owner types a wrong name, then the right one.
- Expected: Wrong: 400. Right: out of reach at once; rows erased after about 5 min (up to 25 h); no orphan rows in any table.

### TL-127 Suspend a workspace

- Status: [ ]
- Mode: stand-in
- Setup: Running stream.
- Steps: Suspend; call; add a connection.
- Expected: Calls and changes refused 403 `WORKSPACE_SUSPENDED`; stream finishes.

### TL-128 Rename workspace

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Two admins.
- Steps: Save routing from the same `version`.
- Expected: One saves, one 409 `CHANGED_MEANWHILE`; omitted fields are preserved.

### TL-132 Two people share one API key

- Status: [ ]
- Mode: stand-in
- Setup: One key, two clients, different conversations.
- Steps: Run 100 turns each in parallel.
- Expected: Conversations keep their own models and connections; spend equals the sum; limits apply to the total.

### TL-133 Several people in one workspace

- Status: [ ]
- Mode: stand-in
- Setup: Four roles active together.
- Steps: Call and edit keys, models and connections concurrently.
- Expected: No 500; each change applied once; usage by person adds up.

### TL-134 Two workspaces side by side

- Status: [ ]
- Mode: stand-in
- Setup: `W1`, `W2` with different keys, rules and connections; same session name and first message.
- Steps: Run load on both.
- Expected: No shared pin, connection, plan state, spend or model; each charged to itself.

### TL-135 Cross-workspace ids

- Status: [ ]
- Mode: stand-in
- Setup: Ids of `W1`'s requests, keys, members, connections.
- Steps: Use them from `W2` by key and by sign-in.
- Expected: 404 everywhere; nothing changes; no reply reveals the owner.

### TL-136 Same idempotency key in two workspaces

- Status: [ ]
- Mode: stand-in
- Setup: As above.
- Steps: Send the same key value.
- Expected: Two separate calls and replies.

### TL-137 Change connections while calls run

- Status: [ ]
- Mode: stand-in
- Setup: Steady load on a connection.
- Steps: Add, disable, reorder, turn models off, delete it.
- Expected: Running calls finish and are charged, with their connection kept on the receipt; new calls follow the change; no 500; nothing held.

### TL-138 Change model rules while calls run

- Status: [ ]
- Mode: stand-in
- Setup: Steady load with sticky conversations.
- Steps: Block the model in use; pin another.
- Expected: The next turn obeys; running calls finish.

## 9. Streaming, cancelling and restarts

### TL-139 Cancel a stream

- Status: [ ]
- Mode: stand-in
- Setup: Slow stream.
- Steps: Close it mid-way.
- Expected: Provider call stopped; cost or hold recorded; slot freed.

### TL-140 Cancel a non-streamed call

- Status: [ ]
- Mode: stand-in
- Setup: Slow call.
- Steps: Close early.
- Expected: It finishes; cost recorded.

### TL-141 Provider cuts a stream

- Status: [ ]
- Mode: stand-in
- Setup: Stand-in drops the connection.
- Steps: Stream.
- Expected: Ends with an error event, never looks complete; not retried.

### TL-142 Provider silent

- Status: [ ]
- Mode: stand-in
- Setup: Short `HEIMDALL_PROVIDER_IDLE_S` and `_TIMEOUT_S`.
- Steps: Stall.
- Expected: Ends at the limit with a 502 or error event; hold counted.

### TL-143 Graceful stop

- Status: [ ]
- Mode: stand-in
- Setup: Calls running.
- Steps: SIGTERM.
- Expected: Running calls finish within 60 s, then exit; costs settled.

### TL-144 Hard kill

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: `HEIMDALL_WORKERS=4`; also 0 and 65.
- Steps: Repeat the cap, rate and sticky cases.
- Expected: Limits hold across processes; invalid values stop start-up.

### TL-147 Bad settings stop start-up

- Status: [ ]
- Mode: stand-in
- Setup: Each variable malformed in turn; short keys; equal keys; http provider URL.
- Steps: Start.
- Expected: Clear configuration error naming the variable, with no secret in it.

## 10. Database loss, update, backup

### TL-148 Database down before a call

- Status: [ ]
- Mode: stand-in
- Setup: Stop PostgreSQL.
- Steps: Send; restart it; send.
- Expected: 503 `LEDGER_UNAVAILABLE` or `DATABASE_UNAVAILABLE`; nothing sent to any provider; recovers without a server restart.

### TL-149 Database lost mid-call

- Status: [ ]
- Mode: stand-in
- Setup: Slow call.
- Steps: Stop PostgreSQL, then let the reply end.
- Expected: No over-cap; hold settled or counted spent after recovery.

### TL-150 Database slow or connections exhausted

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Empty database; a copy at the previous release.
- Steps: Start two servers together.
- Expected: Applied once; old data intact; a changed applied migration stops start-up.

### TL-153 Rolling update

- Status: [ ]
- Mode: stand-in
- Setup: Old and new server on one database under load.
- Steps: Replace one at a time.
- Expected: No 500; caps hold; old server tolerates new columns; own-key and reader-off behaviour only guaranteed once all are updated.

### TL-154 Roll back

- Status: [ ]
- Mode: stand-in
- Setup: Newer schema.
- Steps: Run the previous version.
- Expected: Serves; no data lost.

### TL-155 Backup and restore

- Status: [ ]
- Mode: stand-in
- Setup: Data with connections and spend.
- Steps: `pg_dump`, restore to a new database, start with the same settings.
- Expected: Keys, accounts, spend, limits, connections and log identical; calls work.

### TL-156 Restore with a wrong connection secret

- Status: [ ]
- Mode: stand-in
- Setup: Restored data.
- Steps: Start with another secret and send.
- Expected: Connections unusable with a clear error; no crash; no ciphertext shown.

### TL-157 Container image build and smoke

- Status: [ ]
- Mode: CI
- Setup: `api.yml` run.
- Steps: Trigger the workflow; read the `image` job.
- Expected: Image builds; `/healthz` and migrations pass on an empty database.

### TL-158 Container tests and coding checks

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Mixed traffic.
- Steps: `GET /v1/requests` with `key`, `state`, `model`, `since`, `before`, `limit`.
- Expected: Newest first, correct filters; never any prompt or answer.

### TL-161 Receipt

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Multi-task conversation.
- Steps: `GET .../tasks`.
- Expected: Kinds, order, models, cost, result; no words.

### TL-164 Outcome report

- Status: [ ]
- Mode: stand-in
- Setup: A finished request.
- Steps: POST `tests`, `user`, `judge`; a bad source; another workspace's id.
- Expected: 204 for the three; 400; 404.

### TL-165 Usage totals

- Status: [ ]
- Mode: stand-in
- Setup: Known traffic including unknown costs and reader calls.
- Steps: History by day, week, month, year; by model, key, task, connection, person.
- Expected: Sums equal what counts against the cap; a `call` key sees only itself.

### TL-166 CSV export

- Status: [ ]
- Mode: stand-in
- Setup: Key names beginning with `=`, with commas and quotes.
- Steps: Download.
- Expected: Latest 10,000 rows; opens safely; no formula runs.

### TL-167 No text or secrets anywhere

- Status: [ ]
- Mode: stand-in
- Setup: Unique markers in prompts, answers and provider keys.
- Steps: Run all paths including errors; search database and logs.
- Expected: Found only in the stored idempotent reply (24 h).

## 12. Evidence report (queued)

### TL-168 Report contents

- Status: [ ]
- Mode: stand-in
- Setup: Seeded requests, signs, outcomes, costs.
- Steps: `GET /v1/workspaces/{id}/evidence` for `week`, `month`, `quarter`.
- Expected: Counts, pass rate, 95% Wilson interval, cost per success, best model, trouble and complaint rates, `unknown`, `judge_reports` apart.

### TL-169 Minimum 30

- Status: [ ]
- Mode: stand-in
- Setup: 29, then 30 reports.
- Steps: Read.
- Expected: Under 30: rate, interval and cost null, `enough_data` false.

### TL-170 Counting caps

- Status: [ ]
- Mode: stand-in
- Setup: One key sends 100 successes; one conversation likewise.
- Steps: Read.
- Expected: At most 10 count per key and per conversation per bucket.

### TL-171 Caller-named kinds apart

- Status: [ ]
- Mode: stand-in
- Setup: Requests with `Heimdall-Task`, some continued without it.
- Steps: Read.
- Expected: Listed under `caller_named`, never in `kinds`.

### TL-172 Report isolation and roles

- Status: [ ]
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

- Status: [ ]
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

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Markers: API keys, tokens, private key block.
- Steps: Judge, also with failures and a restart.
- Expected: Secrets absent from what is sent; no text in database or logs.

### TL-179 What is judged

- Status: [ ]
- Mode: stand-in
- Setup: Sample 100%.
- Steps: `auto`, named model, tool-call reply, failed, truncated, oversize, caller-named kind.
- Expected: Only successful `auto`, reader-kind, final-text, in-size ones.

### TL-180 Sample and caps

- Status: [ ]
- Mode: stand-in
- Setup: Default 5%.
- Steps: 2,000 requests over one key and conversation, then over many.
- Expected: About 5%; at most 10 per key and per conversation.

### TL-181 Judge money apart

- Status: [ ]
- Mode: stand-in
- Setup: Small judge budgets; exhausted workspace cap.
- Steps: Judge, exceed budget, start a new month, make the judge fail or omit cost.
- Expected: Cap, key, own-key totals and running slots unchanged; over budget skips; hold settled or kept; budget resets monthly.

### TL-182 Judge never delays or changes picks

- Status: [ ]
- Mode: stand-in
- Setup: Judge takes 60 s or is down.
- Steps: Send load; compare picks with judging off.
- Expected: Reply latency and picks unchanged; held text stays within its bound.

### TL-183 Verdicts in the report

- Status: [ ]
- Mode: stand-in
- Setup: Fake answers yes, no, cannot_tell, probability 0.69, refusal.
- Steps: Read report and receipt.
- Expected: pass, fail, unsure, unsure, unsure; rate, interval, skips, spend; versions never mixed; receipt shows judge and host.

### TL-184 Old server deletes a workspace with judge rows

- Status: [ ]
- Mode: stand-in
- Setup: Old server, new data.
- Steps: Delete on the old server.
- Expected: Succeeds; no rows left.

### TL-185 Real judge

- Status: [ ]
- Mode: stand-in (fake provider; live later if an OpenRouter key is added)
- Setup: Real calls need the owner's separate yes; until then a fake judge.
- Steps: Judge five made-up answers.
- Expected: Pinned host honoured; cost matches usage.

## 14. Screens in a real browser

### TL-186 Public pages

- Status: [ ]
- Mode: stand-in
- Setup: Web app built.
- Steps: Open `/`, `/product`, `/models`, `/setup`, `/self-host`, `/trust`, `/support`, `/changelog`, `/legal/*`.
- Expected: No console errors or dead links; claims match the server.

### TL-187 Docs pages and search

- Status: [ ]
- Mode: stand-in
- Setup: As above.
- Steps: Open `/docs`, guides, reference; search; copy a snippet.
- Expected: Renders; anchors and copy work.

### TL-188 Status page

- Status: [ ]
- Mode: stand-in
- Setup: Server up, then down.
- Steps: Open `/status`.
- Expected: Shows up, then not, on each visit.

### TL-189 Error pages

- Status: [ ]
- Mode: stand-in
- Setup: Any.
- Steps: Unknown address; server down on a workspace page.
- Expected: Not-found and recovery pages; no stack trace.

### TL-190 Sign-in, sign-out and workspace list

- Status: [ ]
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

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: Each role.
- Steps: Invite, change role, cancel, remove, leave.
- Expected: Matches role rules; revoked key names shown.

### TL-197 Requests list and detail

- Status: [ ]
- Mode: stand-in
- Setup: Over one page of traffic.
- Steps: Filter, page, open one, download CSV.
- Expected: Matches the API; connection and reason in words.

### TL-198 Usage page

- Status: [ ]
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

- Status: [ ]
- Mode: stand-in
- Setup: As built.
- Steps: Turn judging on and off; view the report.
- Expected: Wording and numbers as in sections 12 and 13; if there is no screen, note it.

### TL-201 Theme, narrow screen, keyboard, screen reader

- Status: [ ]
- Mode: stand-in
- Setup: All screens.
- Steps: Light and dark, 320 px, keyboard only, reduced motion.
- Expected: Readable, no sideways scroll, focus kept, controls named.

### TL-202 Double click and lost answer

- Status: [ ]
- Mode: stand-in
- Setup: Slow or dropped API.
- Steps: Click save twice; drop the reply.
- Expected: One change; a "No answer came back" message.

### TL-203 Hostile names

- Status: [ ]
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

### TL-214 Live latency and small soak

- Status: [ ]
- Mode: live (Google)
- Setup: Cheapest Google model, cap $0.50.
- Steps: 100 calls, some parallel.
- Expected: All accounted; added latency recorded.

### TL-215 Security headers and cookies

- Status: [ ]
- Mode: stand-in
- Setup: Server and web.
- Steps: Inspect replies.
- Expected: `no-store`, `nosniff`; session cookie HttpOnly, and Secure on https.

### TL-216 Injection and server-side fetch

- Status: [ ]
- Mode: stand-in
- Setup: Hostile ids and filters; image URLs; score and provider URLs.
- Steps: Send.
- Expected: No SQL error, no 500, no Heimdall request to internal addresses, no key sent elsewhere.

### TL-217 Guessing keys and sign-in abuse

- Status: [ ]
- Mode: stand-in
- Setup: Many wrong keys; forged callback and state.
- Steps: Send.
- Expected: All 401; sign-in refused `SIGN_IN_FAILED`; server stays responsive.
