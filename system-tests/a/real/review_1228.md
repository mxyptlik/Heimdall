# Independent integration review · 2026-12-28

| Range from e5bde74 | Decision | Evidence |
| --- | --- | --- |
| Bugfix-4 alone through b583662 | **Unsafe to merge** | A checked native Messages request raises TypeError. Free models can stay hidden after recovery. |
| Entire change through 938bd7a | **Unsafe to merge** | The null handling is fixed. The stale list remains. Translation can exceed spending limits, lose requests on failover and corrupt tool calls. |

I reviewed the source and test changes against the integration base. The traces below use local synthetic requests, isolated test databases and the repository's HTTP stand-in. No live provider was contacted. Paths are relative to `apps/api/src/heimdall_api`. Only the full tip received a full suite.

## Bugfix-4

**1. Native Messages crashes before sending at b583662.** In the integration fixture, connect the Anthropic offer for `test/model` and POST this body to `/v1/messages`.

```json
{"model":"test/model","messages":[{"role":"user","content":"hi"}],"thinking":{"type":"disabled"},"output_config":null,"max_tokens":50}
```

Validation accepts null and disabled thinking prevents an effort default. The ASGI trace is `generate.py:393 → plan.py:187 → provider_fields.py:93`. The membership test `"effort" in sent["output_config"]` raises `TypeError: argument of type 'NoneType' is not iterable`. Zero upstream requests. The same probe at both e5bde74 and 938bd7a returned 200 with one request.

**2. A free model stays missing from the model list after its cooldown. Both tips.** Using `tests/test_zero_price.py` helpers, start `running_app(pool_file=False, catalog=two_models())`, configure only the free OpenRouter offer for X with `out_of_credit`, and have the stand-in return 402. The first named Chat request returned 502. Query `servable(service, workspace, Rules(), ConnectionPolicy(), at_once=False)` during the cooldown. X is absent. Advance the service clock by `FREE_RETRY_S + 1` seconds and restore the normal stand-in. The same listing still excludes X while a named request immediately returns 200. Reproduced at both commits.

`connection_service.py:_without_withdrawn` filters free offers even for listings with `resting=False`. The cache digest in `model_listing.py:158–169` omits `_free_resting`, so expiry alone never refreshes that result.

## Translation at 938bd7a

### 3. Critical · The same paid prompt can pass a key limit or workspace cap

I tested each limit separately. The control request was refused with HTTP 402 and zero upstream calls. Adding an image to assistant history produced HTTP 200 with one upstream call. After settlement, the database comparisons `spent_nanos > limit_nanos` for the key and `spent_nanos > cap_nanos` for the workspace each returned **true** in their respective runs.

Reproduction with `tests/test_integration_e2e.py` and `tests/test_bridge_messages.py` follows. All quantities are synthetic test inputs or calculated reservations.

1. Replace `test/strong` in the test pool with `google/gemini-3-test`. Use the OpenRouter `chat_only()` offer with that ID and maker `google`. Keep its fixture rates of 1 and 2 per million input and output tokens. Set the limit under test to 500000 nanos.
2. POST `/v1/responses` with that model, `max_output_tokens=20` and three turns. The user says `hi`, the assistant has one `output_text` block saying `ok`, then the user sends `" hello" * 1000`. The control requests a hold of 8340000 nanos and gets `KEY_LIMIT_EXCEEDED` or `BUDGET_EXCEEDED`.
3. Append an `input_image` block to the assistant content. Its `image_url` is `data:image/png;base64,` plus 10160 base64 characters from a 50×50 RGB PNG. The body passes validation. The mock Chat response reports 1000 prompt tokens and one completion token, with no supplied cost. Calculated usage exceeds the test limit.
4. The two serialized payloads were byte-for-byte identical at 6252 bytes. The second reserves only 398000 nanos. The upper bound becomes `6252 - 10182 + 2048 + 2240 = 358` input tokens, plus 20 output tokens at twice the rate.

`formats/responses.py:89–101` counts the image. `formats/bridge.py:326–338` retains only text for the assistant. `plan.py:208–215` subtracts bytes for the missing image from the remaining text. The ledger admits that undersized hold. `calls.py:1182–1192` logs the excess and settles actual usage. This requires only input the gateway accepts. The provider sees ordinary text.

### 4. High · Same-model failover loses the prompt and tool schema

I connected two Chat-only offers for the same model, OpenRouter first and Google AI Studio second. POST `/v1/responses` with instructions `keep`, input `important`, function `f` with object parameters, required tool choice and parallel calls disabled. The first stand-in returned 503. These were the captured Chat bodies, shortened to the affected fields.

```json
{"messages":[{"role":"system","content":"keep"},{"role":"user","content":"important"}],"tools":[{"type":"function","function":{"name":"f","parameters":{"type":"object"}}}]}
{"messages":[],"tools":[{"type":"function","function":{"name":null,"parameters":{}}}]}
```

`plan.py:177–180` reassigns `body` to the Chat conversion. The closure at lines 257–258 captures that body. `calls.py:1069` invokes it with the original Responses format. Conversion runs again with no `input`, no `instructions` and already nested functions.

### 5. High · Parallel calls without indices mix arguments

Pass four screened Chat chunks to `bridge.events(...).feed`, each with one `choices[0].delta.tool_calls` entry. Omit the tool index, repeat the ID, and end with `[DONE]`. The bridge explicitly supports omitted indices.

| ID | Argument fragment |
| --- | --- |
| a | `{"x":` |
| b | `{"y":` |
| a | `1}` |
| b | `2}` |

Both Messages `partial_json` and Responses completed arguments give a = `{"x":` and b = `{"y":1}2}`. The expected objects are `{"x":1}` and `{"y":2}`. At `formats/bridge.py:620–633`, any known ID selects the last call instead of its own call.

### 6. High · A malformed tool reply leaves a paid hold open

The Messages stand-in returned Chat HTTP 200 with normal usage, `finish_reason="tool_calls"` and one call whose function was `{"name":"go","arguments":{"x":1}}`. The arguments are a JSON object where Chat expects a string. `Chat.is_reply` accepts the choice. `formats/bridge.py:490 → :451` passes the object to `json.loads`, raising TypeError. The conversion at `calls.py:704` is outside the failure handler and precedes settlement. The ASGI call raised TypeError and the attempt row immediately afterward was `held` with a positive reservation. This proves a stranded hold on that path, without assuming it survives background recovery.

### 7. High · A stream can lose the only tool call and record success

In the Responses streaming fixture, send a Chat data event with an ID, model, and the following choices, omitting the top-level `object`. Follow with a usage-only chunk and EOF without `[DONE]`.

```json
[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"a","type":"function","function":{"name":"go","arguments":"{}"}}]},"finish_reason":"tool_calls"}]
```

Apart from keep-alive comments, the caller received only `response.created` and `response.in_progress`. The receipt said `succeeded` and the attempt was `settled`. The existing Chat reader accepts the event and sets finished for a nonempty choice when the object marker differs from `chat.completion.chunk` (`formats/chat.py:193–224`). The bridge buffers calls until `[DONE]` (`formats/bridge.py:599–618,744–770`). At EOF `calls.py:827–839,911–916` reports success with no tool and no terminal event.

A second trace used a normal chunk marker, the same tool delta, then `data: {"type":"error","message":"busy"}`, usage and `[DONE]`. The caller received `response.failed` but the receipt again said `succeeded`. The existing screening logic recognizes the error type while Chat.read only marks an error field or broken choice. The later done marker sets finished. A control with a nested `error` object produced `response.failed` and an unknown request outcome. The inconsistent error accounting is shared with the existing stream reader.

### 8. Translated usage disagrees with the receipt

For model `gemini-test`, send Chat usage `{"prompt_tokens":10,"completion_tokens":2,"total_tokens":20}`. The streamed Responses receipt recorded 10 input and 10 output tokens with calculated cost. The completed event reported 10 input, 2 output and 12 total. Whole Responses produced the same mismatch. Whole Messages reported 2 output. `formats/chat.py:226–247` accounts for thinking present only in the total. `formats/bridge.py:428–438,496–507` reads raw completion tokens and recomputes the total. This proves incorrect client usage. The receipt used the adjusted count.

### 9. Messages drops document context

A checked user document block with `source={"type":"text","media_type":"text/plain","data":"123"}`, title `title` and context `units are cm` became exactly `{"role":"user","content":"123"}`. The bridge recorded no omitted fields. `formats/bridge.py:163–176` discards both the title and the instruction that supplies the units.

### 10. Responses reports the wrong tool settings

With function `f`, `tool_choice="required"` and `parallel_tool_calls=false`, the translated reply returned `tools=[]`, `tool_choice="auto"` and `parallel_tool_calls=true`. The response builder at `formats/bridge.py:510–525` hardcodes all three for whole and streamed replies.

## Scope and checks

I found no additional demonstrated cross-workspace disclosure, credential exposure, paid selection under a free-only rule or weakened existing test. The stall-test double now accepts the production request argument. The integration test still requires refusal and zero upstream calls with auto-switch off. The door and pricing expectations changed with the supported behavior. These observations cover local checks only. Real provider compatibility remains unproven.

## One full gate run at 938bd7a18d37732cecf2fdc5cb1bfc7c94db9b8b

I used a new detached worktree and a clean environment carrying only HOME, PATH and TEST_DATABASE_URL. Provider credentials were unset. The local combined script already embeds the web commands, so I ran its API section followed once by the standalone web script. I redirected the worktree paths and retained output normally suppressed by the scripts. No container tests or live provider calls ran.

| Step | Result |
| --- | --- |
| Ruff format and lint | 227 files formatted correctly, lint passed |
| mypy | 243 source files passed |
| API pytest including early checks | 3451 passed, 26 deselected, 1 warning in 675.03 seconds |
| Frozen pnpm install, docs build, UI typecheck | All passed |
| Web tests | 329 passed across 35 files |
| Web typecheck and lint | Both passed |
| Final gate worktree status | Clean |

All gate exit codes were zero. No gate failures. Two warnings including setup were retained.

- During locked setup, uv could not hardlink files and fell back to full copies, with a possible performance penalty. It suggested copy mode for caches on another filesystem.
- Pytest reported one StarletteDeprecationWarning at `fastapi/testclient.py:1`. Using `httpx` with `starlette.testclient` is deprecated. The warning recommends installing `httpx2`.

Separate from the gate, an initial standalone bugfix-4 probe lacked the migration directory and stopped during fixture setup. I included the matching migrations and reran that probe successfully. The failed setup may have left an empty disposable test database. I did not remove any database whose ownership I could not verify.
