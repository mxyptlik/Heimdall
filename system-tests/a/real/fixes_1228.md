# Integration fixes · 28 December 2026

The final gate at `11d7972` passed. The API suite ran in 654.02 seconds with 3,485 passed and 26 deselected under `not container`. The only warning came from Starlette deprecating httpx in TestClient and recommending httpx2. All 329 web tests passed in 35 files. Format, lint, mypy, installation, docs build, both type checks and both test commands exited zero. The worktree was clean.

After restart the saved counters matched the handover. Google had used 16 of 30 including list reads, OpenRouter 15 of 45 for the UTC day, and Go 3, 3 and 4 of 15 for Claude Code, Codex and OpenCode respectively, plus a separate earlier switch call. The following counts are additional calls. Dry runs use local stand-ins. The before traces are in [the independent review](review_1228.md).

| Finding | Before | After | Real or stand-in | Evidence | Calls used |
| --- | --- | --- | --- | --- | --- |
| 6 | Object-valued tool arguments raised TypeError and left a hold open. | Pass | Stand-in | The running server rejected the malformed Chat response through both Messages and Responses with HTTP 502 and PROVIDER_FAILED. Public usage showed no outstanding hold after each request. | 2 local, 0 real |
| 7 | Truncated tool streams and explicit errors could be recorded as successful. | Pass | Stand-in | For each of Messages and Responses, sent EOF before DONE, an error followed by DONE, an object-valued tool delta, and an empty stream. Each returned exactly one error, no successful terminal event, an unknown receipt and no running hold. | 8 local, 0 real |
| 3 | Removing an assistant image in translation reduced the reservation enough to exceed either limit. | Pass | Real Google connection | On Responses, the text control and the same prompt with a 50×50 PNG both returned 402 KEY_LIMIT_EXCEEDED under the key limit and 402 BUDGET_EXCEEDED under the workspace limit. The outbound guard saw no attempted model call. | 0 provider calls during four checks. 1 Google list read for shared setup. |
| 8 | The client saw 2 output tokens when the receipt counted 10. | Pass | Real Google and stand-in | A live streamed Responses call showed 7 input, 1 output and 8 total, matching the receipt. With thinking counted only in a synthetic total of 20, whole and streamed Messages and Responses all matched the 10 output tokens on their receipts. | 1 Google, 4 local |
