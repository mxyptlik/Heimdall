# How Heimdall chose a model on 28 December 2026

Server commit `8cf2804`. After a dry run, five independent Chat Completions requests used `model: auto` in the same workspace. Each began at least 75 seconds after the previous reply. The workspace connected OpenRouter free and OpenCode Go. It allowed three answering models, listed below. The free decision model was `perplexity/pplx-decider-flash-v1.3:free`. Google was disabled.

The decision model classifies the task. Heimdall ranks the answering models. The decision columns show the returned task choice, its receipt share and the other returned choices in the order `change / uses / wrong`. A reader refusal counts as fallback. Candidate scores are the public receipt’s rounded cautious strengths, not probabilities.

- **HY4** is `tencent/hy4-flash` on Go.
- **Super** is `nvidia/nemotron-3.5-super-vl:free` on OpenRouter.
- **Lightning** is `nvidia/nemotron-3.5-lightning:free` on OpenRouter.

| Task | Reader HTTP and choice | Share | Change / uses / wrong | HY4 | Super | Lightning | Pick and reason |
| --- | --- | ---: | --- | ---: | ---: | ---: | --- |
| Translation | 200 translate | 0.992651 | new / yes / no | −0.31 | −0.79 | −0.94 | HY4 strongest_below_pass_mark |
| Code fix | 200 change-codebase | 0.517783 | same / no / yes | −0.31 | −0.72 | −0.94 | HY4 strongest_below_pass_mark |
| Summary | 200 summarise | 0.955937 | new / yes / no | −0.31 | −0.79 | −0.94 | HY4 strongest_below_pass_mark |
| Maths | 200 answer-question | 0.801010 | new / no / no | −0.31 | −0.57 | −0.95 | HY4 strongest_below_pass_mark |
| Tool | 200 use-tools | 0.967780 | new / no / no | −0.31 | −0.56 | −0.81 | HY4 strongest_below_pass_mark |

**No task changed the winning model.** All five reader calls returned real classifications. None used fallback. The receipt for each request counted three candidates and zero passing. In `apps/api/src/heimdall_api/ranking.py`, cautious strength subtracts estimated error from strength. In `value.py`, the pass mark is 1.0. With no passer, Heimdall chose the strongest usable candidate. This explains `strongest_below_pass_mark` even for translation with a reader share above 99%.

HY4 used overall evidence throughout. Related-task evidence improved Super’s code, maths and tool scores and changed Lightning’s maths and tool scores. Both free candidates had the free-tier limits flag. HY4 remained strongest even before considering those flags.

## Replies and checks

1. **Translate** — The prompt asked for French for “The bakery on Plum Street opens at seven.” The first version translated the street name as “rue des Prunes”. The answer also supplied “La boulangerie de Plum Street ouvre à sept heures.” **Correct in the name-preserving version.** It separately marked “du matin” as conditional because the original gave no time of day.
2. **Code fix** — The prompt asked for the fixed function only. The answer was `def add(a, b):` followed by an indented `return a + b`. **Correct.** Its Python syntax tree matched the expected function.
3. **Summarise** — “The fictional town of Varnholt voted to plant 200 riverside lime trees, which volunteers will water for two years.” **Correct.** One sentence retained the vote, tree count, location, volunteers and duration.
4. **Maths** — The reply converted 2 hours 15 minutes to 2.25 hours and divided 180 km by 2.25 hours for **80 km/h, correct**.
5. **Tool call** — The request asked for Lisbon weather via `get_weather`. **Failed.** HTTP 200 and a settled receipt, but the first Chat choice exposed neither nonblank content nor a tool call. The provider log retained the text marker `tool_calls` only, which cannot establish a valid function or arguments. No retry. This native Chat trace does not identify whether the provider or the gateway caused the empty result.

## Claude Code with auto

One confined live run after a dry run, on the same addition bug in calc.py. The free reader returned HTTP 200 with `change-codebase` (share 0.980634) and same / no / yes. The Messages receipt showed only HY4 at high effort, −0.31 overall. Of the other entries, 66 were over the spending limit and 255 outside the list. No candidate passed. HY4 won under `strongest_below_pass_mark`. Two continuation receipts kept HY4 under `tool_call_open`.

Claude Code fixed the file and ran the unchanged test. Independent verification passed. Three Go requests succeeded. The relay stopped the next turn upon seeing TEST-OK, producing client exit 1.

The five tasks added five OpenRouter reader calls and five Go completions on the switch counter. Claude Code added one reader call and three Go completions. Final counts were OpenRouter 21/45 today, Go 6/15 on the switch counter and 12/15, 8/15, 8/15 for Claude Code, Codex and OpenCode. No Google calls or retries in this experiment.

## Lisbon investigation at 8cf2804

The original empty result came through native, nonstreaming Chat. This path does not translate the reply. In `calls.py`, `_whole` reads the upstream bytes, validates the parsed response, and returns those bytes unchanged when there is no bridge. The original trace retained only the marker `tool_calls`, which can be a finish reason alone. The original raw body is unavailable.

For the repeat, the synthetic user message was “What is the weather in Lisbon today? Use the get_weather tool.” The same function schema required a string city. The request used auto, 2,000 maximum tokens and no stream. Only Go was connected to isolate HY4. The direct check used the exact outbound request body captured on the routed call.

- **Real routed check.** HTTP 200. Go returned one get_weather call with Lisbon. The public and upstream JSON matched after redaction. The successful receipt had one settled attempt.
- **Local stand-in.** Setting content to null, tool_calls to an empty list and finish_reason to tool_calls produced HTTP 200 with the same empty message. The request was succeeded and the attempt settled. This reproduces the symptom without any lost translation.
- **Assessment.** An attempt may settle usage even if there is no usable answer. That is distinct from a successful request. An empty tool completion with no text, tool, refusal or other output should not count as a successful answer. In `formats/chat.py`, `is_reply` and `_normal` accept a nonempty choices list without an error. They do not require a usable message. No evidence showed Heimdall dropping a tool call, so no code changed.

The [Go upstream body](lisbon_upstream.json) and [public body](lisbon_public.json) contain the whole JSON replies, formatted with headers, identifiers and private allowance data excluded. The local harness blocked the first direct attempt before transmission. The separate direct client omitted the adapter’s client and session settings and received HTTP 400. Its status check stopped capture before saving the error body. This leaves two actual Go requests and three counter debits, including the local block. No automatic retries.
