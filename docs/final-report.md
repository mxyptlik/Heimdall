# Final report (draft, 2026-12-27)

## Answer first

- The work that was queued is built and merged into `task/t3-integration`, including bug-fix rounds 1 and 2.
- The last full run recorded (bug-fix round 2, `335b8d5`): **3099 tests passed, 26 left out, web 329 passed**, and an old-server/new-server check passed 16 of 16.
- Testing was almost all against **fake providers**. Real providers were called very little. Total real cost recorded: **$0.0000105**.
- Bug-fix round 3 is **not finished**.
- One new small finding from the last cases: streamed replies carry a weaker "do not store" header than the rest (TL-215).
- It is not yet proven ready for real customers with real money. See "Not verified" below.

## 1. Merged rounds

Each round had a separate check, a full test run and an old-server/new-server check before it was merged.

| Round (commit) | Full run: passed |
| --- | --- |
| 1 (`6cdac9f`) | 2614 |
| 2 (`e78b01f`), spend limit on your own keys | 2723 |
| 3 (`17d2e57`) | 2764 |
| 4 (`9f55af1`) | 2784 |
| 5 (`8cb1d02`), judge of finished answers (off unless turned on) | 2942 |
| Launch readiness (`888d3ab`) | 2953 |
| Bug fixes 1 (`482b9c1`) | 2979 |
| Bug fixes 2 (`335b8d5`) | 3099 |

Each of these runs left out 26 tests. Round 3 first failed its old/new check (a database step was too slow on a large table) and was fixed before merging.

## 2. Testing phase

- A library of 263 cases is in `docs/test-library.md`. Its last count: **180 ticked, 83 not** (7 failing, 32 partly scripted, 44 not run). That count was taken on `888d3ab`; later results are in the `STATUS.md` files under `system-tests/` and are not all ticked in the library yet.
- GitHub checks, including container tests and both images, were reported green on `482b9c1` (draft pull request 11).

## 3. Bug-fix rounds

- **Round 1 (merged):** a missing backup warning, a wrong error when all of a key's models are blocked, a judge skip that was not counted, a slow text pattern that could freeze the server, and a limit on heavy reads.
- **Round 2 (merged):** provider errors are cleaned in one place and never pass keys or account links to callers; a busy database answers "busy, try again" instead of a crash; old stored replies are now cleared in batches.
- **Round 3 (in progress):**
  - A free model is refused when the account has no credit.
  - Two calls that use up a plan at the same moment both get "busy" instead of one moving to the paid key. No money is overspent.
  - 20 "try now" presses at once use up the database connections.
  - One test that sometimes fails.
  - Found last: a streamed reply says `no-cache` instead of `no-store`. Small; not yet on a fix list.

## 4. Speed, load and 2-hour run

Fake providers, one 4-core computer that also ran the test tools. These are not production figures.

- Time Heimdall adds: about 5 ms in the middle case (TL-205). With 100 calls at once, about 13 ms in the middle and 96 ms for the slowest 5 in 100 (TL-214).
- 2-hour run: memory stayed flat at about 82 MB. Passed.
- Storage: about 2.3 GB per million requests in the database.
- Stored replies: did not clear on the old code; passed after the round 2 fix, with 100,000 requests.
- Past its limit (1,600 callers, one worker) the server answers "busy" (503), with no crashes.
- **Open:** throughput fell from about 196 requests a second at 25 callers to about 80 at 100 callers. The cause is not yet confirmed.
- **Open:** with four workers, 1 call of 2,217 failed as "provider failed". It is probably from the fake provider; not confirmed.

## 5. Live checks

| Provider | What was seen |
| --- | --- |
| Google | Model list read; one call passed on `gemini-3.1-flash-lite` ($0.0000105). An older model answered "not found", probably because of the account; not proven. A made-up key was refused. |
| OpenRouter | First call refused: no credit (402). A later free-model try was stopped inside Heimdall, so nothing was sent (a round 3 item). |
| Vercel | Refused: the account needs a payment method. |
| OpenCode Go | Usage windows read. No model call: the weekly plan was used up. |
| OpenCode Zen | Refused: needs credit (402). |

The live budget is now $0. Only free calls are allowed, one try each.

## What is NOT verified

- **Real providers**, beyond the few calls above. No real streamed call with its cost matched against the provider's figures.
- **OpenRouter serving** and **OpenCode Go serving**: no successful real call.
- **Vercel, OpenCode Zen and the real judge:** tested with stand-ins only. The real task reader (decision model) was not reached either.
- **Real Google sign-in** and a **real mail service** (needs you).
- **Railway:** there is a deploy guide, but nothing was deployed.
- **Screen reader:** contrast, headings and names were checked by script; nobody listened with a screen reader.
- **Real agents** (Claude Code, Codex, OpenCode) doing a real task through Heimdall.
- **Public pages:** their claims were not all read against what the server does.
- A database running out of disk space, and load on real production hardware.
