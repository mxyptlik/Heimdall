# Group a: scripting of unwritten cases, on 335b8d5

Run: `apps/api/.venv/bin/python system-tests/a/<file> TL-000`. Stand-ins only.
"existing" names are in `apps/api/tests`; they were read, not run here.

| Case | Result | Proof |
|---|---|---|
| TL-092 | passed | money.py |
| TL-093 | passed | money.py |
| TL-096 | passed | money.py |
| TL-097 | passed | money.py (plan served with no money left); covered and balance sources: existing test_own_key_spend.py::test_only_a_call_the_plan_is_said_to_cover_stays_out_of_the_limit |
| TL-224 | proven by existing test | test_keys.py::test_a_limit_starts_again_each_period_and_late_bills_stay_in_theirs |
| TL-225 | passed | money.py |
| TL-050 | passed | connections.py; two plans by renewal date (the API allows one plan provider): existing test_choosing_connections.py::test_plan_prefers_earliest_renewal_then_unknown_last_and_position_then_id |
| TL-053 | passed | connections.py; doubling to 8 h and try-now keeping attempts: existing test_plan_usage.py::test_backoff_doubles_from_15m_and_caps_at_8h, test_plan_usage_integration.py::test_unknown_renewal_uses_growing_backoff_and_skips_until_due and ::test_try_now_makes_refresh_due_and_a_failed_probe_grows_backoff |
| TL-056 | passed | connections.py; inside a tool loop: existing test_integration_e2e.py::test_a_conversation_moves_back_to_a_renewed_plan_only_between_tool_calls |
| TL-063 | passed | connections.py |
| TL-070 | passed | off switches: lists.py; on: existing test_workspace_serving.py::test_a_model_only_the_list_shows_is_named_or_pinned_and_never_auto, ::test_the_router_serves_an_own_model, test_workspace_own_lists.py::test_no_workspace_reaches_anothers_models |
| TL-071 | passed | lists.py |
| TL-222 | failed | money.py, see FINDINGS.md: neither call gets the paid fallback |
| TL-244 | passed | plans.py (see FINDINGS.md for many try-now presses at once) |
| TL-246 | proven by existing test | test_plan_usage.py::test_a_previous_version_running_out_after_a_renewal_drops_the_old_time and ::test_a_retry_schedule_change_keeps_the_time |
| TL-091 | passed | money.py |
| TL-145 | passed | connections.py |
| TL-237 | passed | lists.py |
| TL-107 (new wording) | passed | worded.py; b/keys.py still asserts the old code |
| TL-232 (new wording) | passed | worded.py; b/isolation.py still asserts the old behaviour |

TL-069 (an earlier finding) passes on 335b8d5. TL-074 failed once in the full connections.py run ("read without
a key"), as the library already records for the full file; it passes alone and is not in this group.

## TL-017, real agents, reply only (2026-12-27, product code of 335b8d5)

`clients.py`; stand-in model; shell and file tools denied. Official npm packages, new home folder, proxy refusing outside calls
(a program ignoring proxy variables would not be stopped by it).

| Agent | Result | Seen |
|---|---|---|
| Claude Code 2.1.358 | passed | 1 request (Messages) in the log under its key; no outside call |
| Codex 0.180.0 | passed | 1 request (Responses) in the log under its key; no outside call |
| OpenCode 1.19.6 | passed | 2 requests (Chat) in the log under its key; tried registry.npmjs.org, refused, still replied |

Not covered: the case's "change a file, run a check" step. TL-017 is therefore only partly done.
