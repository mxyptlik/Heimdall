# Group B cases: formats, choosing and screens

Run on 2026-12-27, code 335b8d5, stand-ins only. No product failure found.
Tests named below are in `apps/api/tests` and were not rerun here.

| Case | Result |
|---|---|
| TL-005 | passed: `b/rest_formats.py` (auto, Messages and Responses, thinking blocks), `a/formats.py` (chat); also `test_step2.py::test_three_step_tools_with_the_{anthropic,openai_responses}_client` |
| TL-006 | passed: `b/rest_formats.py` (links, PDFs, worst-case hold, named refusal), with `test_any_agent.py` for inline images and files. A PDF by link in Chat Completions is not a form that API has |
| TL-025 | passed: `b/rest_choosing.py` |
| TL-026 | passed: `b/rest_choosing.py` (thinking budget), `a/choosing.py`; also `test_red_team.py::test_a_short_answer_never_gets_long_or_unnamed_thinking` and `::test_the_callers_effort_goes_to_a_model_that_accepts_it` |
| TL-029 | passed: `b/rest_choosing.py` |
| TL-030 | passed: `b/rest_choosing.py` |
| TL-035 | proven by `test_preferences.py::test_a_choice_with_a_catch_gets_a_warning` (all warnings, NO_TOOLS too); saving passed in `a/choosing.py` |
| TL-038 | passed: `b/rest_choosing.py` |
| TL-043 | proven by `test_reader.py::test_a_slow_reader_is_left_behind_with_its_money_counted`, `::test_other_unsure_and_declined_answers_name_no_task`, `::test_three_failures_pause_it_and_one_request_tries_again`, `::test_a_good_answer_names_the_task_and_is_paid_for_once` (price cap: no per-request fee), `test_live.py::test_auto_chooses_in_every_format_with_the_reader_broken` |
| TL-074 | proven by `test_keyed_refresh.py::test_app_only_refreshes_keyed_sources_whose_keys_are_configured`, `::test_a_keyed_redirect_to_another_host_never_sends_the_key_there`, `::test_keys_are_never_logged_on_success_failure_or_redirect` |
| TL-162 | passed: `b/rest_formats.py` (`empty`); the other signs proven by `test_signs.py::test_signs`, `::test_an_answer_that_was_cut_off_says_so`, `::test_a_report_counts_for_more_than_a_sign`, `::test_a_request_is_judged_by_the_one_after_it` |
| TL-191 | passed: `c/screens_workspace.py`, `c/screens_gaps.py` (own-key spending on and off) |
| TL-192 | passed: `c/screens_workspace.py`, `c/screens_gaps.py` (copy) |
| TL-193 | passed: `c/screens_workspace.py`, `c/screens_gaps.py` (limits, models, connections, expiry, delete) |
| TL-194 | passed: `c/screens_workspace.py` |
| TL-195 | passed: `c/screens_workspace.py`, `c/screens_gaps.py` (auto-switch, turn off, reorder, models off, ran out, not offered, delete) |
| TL-196 | passed: `c/screens_workspace.py` |
| TL-197 to TL-200 | passed: `c/screens_data.py`; TL-199 with own-key spending off in `c/screens_gaps.py` |
| TL-201 | passed: `c/screens_access.py`, `c/screens_gaps.py` (contrast, headings, landmarks, names). How a real screen reader sounds still needs a person |
| TL-258 | passed: `b/rest_settings.py` (the test makes its owner a member of the server's own workspace in the database) |
| TL-259 | passed: `b/rest_settings.py` |
| TL-260 | passed: `b/rest_settings.py`. The kept file is loaded just after start-up, not before the first request |
| TL-261 | passed: `b/extra.py` (host and port), `c/screens_gaps.py` (site address, API address, build folder) |

## Left-over cases

Run on 2026-12-27, same code (335b8d5), stand-ins only. Cases that neither group a nor group b above had.

| Case | Result |
|---|---|
| TL-028 | proven by `test_live.py::test_a_model_too_weak_for_the_new_task_is_left` and `::test_a_task_seen_twice_moves_to_a_much_cheaper_model` (router level, not through the server) |
| TL-072 | proven by `test_workspace_lists.py::test_a_short_list_is_believed_the_third_time` (empty and short), `::test_schedule_backoff_leases_and_seven_days`, `::test_a_failed_reading_keeps_the_last_good_list` |
| TL-100 | partly: hidden when off (`c/screens_gaps.py`), changed on the page (`c/screens_data.py`), developer 403 passed earlier. Clearing the limit on the page not checked |
| TL-106 | passed now: `b/keys.py` (the earlier failure is fixed) |
| TL-111 | passed: `b/leftover.py` (owner of the server's own workspace added in the database) |
| TL-121 | passed: `b/leftover.py` (mail stand-in on 127.0.0.2 with a made-up certificate, ports 465 and 587; nothing is sent without encryption) |
| TL-127 | passed: `b/leftover.py` |
| TL-140 | partly: leaving after the call is sent passed (`b/leftover.py`). Leaving before needs a hook inside the server |
| TL-175 | passed: `b/leftover.py`; screen wording by `apps/web/test/judge-form.test.tsx` |
| TL-177 | passed now: `b/judge.py` (the earlier failure is fixed) |
| TL-215 | failed: `b/leftover.py`, see FINDINGS.md. Everything else in the case passed |
| TL-223 | proven by `test_keys.py::test_a_limit_starts_again_each_period_and_late_bills_stay_in_theirs` and `test_one_trip.py::test_a_period_rolling_over_between_hold_and_settle_counts_as_before` (the period is moved in the database) |
| TL-017, TL-186 | not run: real agents would have to be set up; the public pages' claims need reading by hand |

`test_workspace_lists.py`, `test_live.py`, `test_keys.py` and `test_one_trip.py` were rerun: 100 passed.
`judge-form.test.tsx`: 4 passed.

## TL-186, public pages and docs read against the server (2026-12-27, code of bugfix-3)

Read: the pages under `apps/web/src/app`, the landing components, `content/docs`, `README.md` and
`apps/api/README.md`. Only these three claims were changed. Console errors and dead links: the screen
cases of group c, not rerun. Web tests for links and docs pages: 12 passed.

| Where | Before | After | Code |
|---|---|---|---|
| `/models` notice | "They do not update themselves yet." | "Only newly sold models are added by themselves." | `rediscovery.py`, `discovery.py` (hourly lists add new models; scorecard cards keep their facts) |
| `content/docs/concepts/model-profiles.md` | "These facts are a snapshot and do not update themselves." | "These facts are a snapshot: newly sold models are added by themselves, but the facts for the rest do not update." | the same |
| `content/docs/reference/errors.md`, `KEY_HAS_NO_CONNECTION` | "The key's saved choice of connections is not valid." / "No. Change the key" | "The key's connections are not valid or not allowed here." / "No. Change the key or the workspace" | `preferences.py` `connection_policy_for` (also raised when the workspace allows none of them) |

Not changed, seen: the error table has no row for `DATABASE_UNAVAILABLE`, `MODELS_UNAVAILABLE` or
`INTERNAL`. `/trust` says spending stops at the cap, which is true unless the server sets
`HEIMDALL_OWN_KEY_SPEND=on`; then plan calls are not stopped (said in the cost guide).
