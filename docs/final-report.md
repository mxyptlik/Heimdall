# Final report (draft, 2026-12-27)

## Answer first

- The work that was queued is built and merged into `task/t3-integration`, including bug-fix rounds 1 and 2.
- The last full run recorded (bug-fix round 2, `335b8d5`): **3099 tests passed, 26 left out, web 329 passed**, and an old-server/new-server check passed 16 of 16.
- Testing was almost all against **fake providers**. Real providers were called very little. Total real cost recorded: **$0.0000105**.
- Bug-fix round 3 is **not finished**.
- One new small finding from the last cases: streamed replies carry a weaker "do not store" header than the rest (TL-215).
- It is not yet proven ready for real customers with real money. See "Not verified" below.

## Where we are against the initial design

**Done:** build steps 1-5; phases 1 and 3.
**Now:** at checkpoint A (step 6 in the architecture list). The paid half of the test needs money and the live budget is $0. Parts of phases 4, 5, 7 and 8 were built without that decision.
**Outstanding:** build steps 7 and 8, phase 6 and checkpoint B not started; steps 6 and 9, checkpoint A and phases 2, 4, 5, 7, 8 partly done.

Judged on the Python code and tests of `origin/task/t3-integration` (`335b8d5`). Test names were read for this section, not re-run; the last full run is in section 1. "Done" means done against stand-in providers, not real ones.

### Build steps (`docs/architecture-v2.md`)

| Step | State | Evidence | Missing |
| --- | --- | --- | --- |
| 1 Server, ledger, hold and settle, safe repeats | done | `tests/test_step1.py::test_200_at_once_never_pass_the_cap`, `::test_same_key_at_once_makes_one_call`, `::test_no_database_means_no_call` | |
| 2 Provider call, streaming, cancel, tools, three formats | done | `tests/test_step2.py::test_text_arrives_before_the_model_finishes`, `::test_cancelling_stops_the_provider_and_finds_the_real_cost`, `::test_three_step_tools_with_the_anthropic_client` | |
| 3 Router v0, pinning, `auto`, receipts | done | `tests/test_step3.py::test_auto_works_in_every_format_with_a_full_receipt`, `::test_a_named_model_is_never_swapped` | |
| 4 Keys, workspaces, sign-in, limits | done | `tests/test_step4.py::test_a_suspended_workspace_cannot_spend`, `::test_signing_in_never_leads_to_another_site` | |
| 5 Evaluation lab | done | `tests/test_step5.py::test_every_baseline_is_reported_with_intervals`, `tests/test_step5_container.py::test_a_right_answer_passes_and_a_wrong_one_fails` | |
| 6 Decision models compared | partly | `tests/test_step6.py` covers the comparison tool; `lab/decisions.md` says "Not decided" | One model has answered only 20 questions; the pass test is not met, and that file says this data cannot tell |
| 7 Live check and pilot | not started | No pilot code or result; section 5 lists a few connection calls only | One request matched to the provider's bill, then 100 prompts |
| 8 Decide | not started | No single-model holdout in `src/heimdall_api` | Needs step 7 |
| 9 Console and savings report | partly | Console pages for keys, logs, a request and usage; `evidence.py` serves `/v1/workspaces/{workspace}/evidence` | The comparison with one model and the savings figure; no console page shows the evidence report |

### Phases and checkpoints (`docs/build-plan.md`)

| Phase | State | Evidence | Missing |
| --- | --- | --- | --- |
| 1 Know the models | done | `tests/test_ranking.py::test_every_task_gets_a_full_order`, `::test_it_still_does_when_scores_prices_and_facts_are_missing` | |
| 2 Let any agent in | partly | `tests/test_any_agent.py::test_official_clients_can_send_images`; tool tests in `test_step2.py` | The official Open Responses tests have not been run (`apps/api/README.md`). The three agents each got a short reply (`system-tests/a/clients.py`), tools denied |
| 3 Choose live | done | `tests/test_live.py::test_auto_chooses_in_every_format_with_the_reader_broken` | |
| Checkpoint A | partly | `lab/gain.py`, `tests/test_gain.py` (free half) | The paid test and the go or stop decision |
| 4 See how it went | partly | `signs.py`, `tests/test_signs.py::test_a_request_is_judged_by_the_one_after_it` | A test on recorded conversations from several agents, with false alarms counted. The build plan records that the signs miss most real failures |
| 5 Stay and move | partly | `live.py`; `tests/test_live.py::test_never_moves_inside_a_tool_call_unless_it_must`, `::test_a_conversation_stays_until_its_work_changes` | Stuck work does not move (`plan.py` only records the signs); lost context is not counted |
| 6 Learn | not started | Nothing in `live.py`, `ranking.py` or `value.py` reads results | All of it, including the simulation |
| Checkpoint B | not started | No whole-task comparison in `lab/` | All of it |
| 7 Show it | partly | Console page `logs/[requestId]` has "Why this model?" | A comparison page; no new person has tried it unaided |
| 8 Go live | partly | `tests/test_launch.py::test_readiness_follows_the_database_and_liveness_does_not`; backup cases in `system-tests/b/backup.py`; `docs/deploy-railway.md` | Nothing is deployed; monitoring on real hosting; website claims not all checked |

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
- GitHub checks, including container tests and both images, were reported green on `482b9c1` (draft pull request 11), and reported green by the manager on `335b8d5`.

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
- Throughput drop from about 196 to 80 requests a second: the cause was the test's load generator, not Heimdall. With 200 callers and one server process, one generator reached 101 a second with the server using 0.52 of a core; four generator processes reached 187 a second at 0.93 of a core. No product change; the load script is still to be fixed.
- With four workers, 1 call of 2,217 once failed as "provider failed" (502). It did not recur on a repeat of the full TL-211, which passed with no errors. The only provider was the fake one. The exact reason is unknown, as the first run's logs were not kept.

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
- **Real agents** (Claude Code, Codex, OpenCode) doing a real task through Heimdall with a real model. On 2026-12-27 each got one short reply through a local Heimdall with a stand-in model and tools denied (TL-017, partly: no file was changed).
- **Public pages:** their claims were not all read against what the server does.
- A database running out of disk space, and load on real production hardware.
