You are **Verify4-Delete**, read-only verifier for Fix4b design reconciliation on Heimdall Task 3 branch `task/t3-fix4b-sticky` (`857057b`, based on `166add6`/`7065f99`) in worktree `/workspaces/agent-t3-verify4-delete`. Do NOT modify repo files, branches or worktrees; temp scripts only inside `.verify-tmp/`; never /tmp, /home, other `/workspaces/agent-*` worktrees or external paths; never .env; no container tests.

Final design decisions (settle-after-delete + locking + revision):
- On successful settle if serving target connection was deleted mid-flight: commit new `model`/`effort`/`task`/`task_id`; fallback ONLY connection fields to prior committed S0 if live & same workspace; if S0 deleted/foreign -> NULL/delete empty session_connections row; never resurrect deleted target; never overwrite valid prior S0 with NULL.
- D1 final: **NO policy recheck (`_may_restore`) on successful settle fallback**; preserve committed S0 regardless of current disabled/policy/no_training/auto_switch; chooser filters later.
- On missing-target fallback with prior S0, `written_ticket` should be request ticket ordering barrier while `committed_ticket` preserved; verify implementation/test behavior; older late settle cannot overwrite.
- Locking: acquire `SELECT ... FOR KEY SHARE` on connection IDs involved (target and fallback S0) and task IDs being committed/restored in deterministic order BEFORE taking `FOR UPDATE`/session row lock; process settled/delete race without FK error/deadlock; apply in `_finalize_pending_safe`, `_commit_serving`, `_commit_session_pin`.
- D3 revision: increment revision only on ownership/current-state transitions (own pending finalize, newer success replacing lower pending, clean/no-writer commit, pending CAS, sweep restore, rollback restore). **Do NOT increment revision on committed-only piggyback updates while a newer pending owner remains** (both `_commit_session_pin` committed-only branch and `_commit_serving` pending-writer branch); pending owner's `memory.revision` must remain valid.
- `settle_unknown` fields? session pin retains pinned model/task according existing; verify twisted cases.

Inspect diff `7065f99..HEAD`, focusing on `_finalize_pending_safe`, `_commit_serving`, `_commit_session_pin`, `_write_pin_pending`, tests.

Verify empirically with targeted tests/temp Postgres repros:
1. Commit S0 prior, reserve serving target T, delete T before settle -> both core.session_connections and core.sessions preserve connection baseline S0 (`connection_id=committed_connection_id=S0`), no T, new model/effort/task/task_id committed, commit ticket baseline behavior/ticket barrier; `connection_for.before == S0`; repeat with settle_unknown.
2. Disable/narrow policy/no_training/auto_switch off S0, delete T, settle -> S0 preserved (D1 no policy recheck), chooser excludes S0 at use; no T resurrection.
3. No prior S0: delete T, settle -> connection fields NULL, no ghost pending; prior S0 also deleted -> NULL/delete no FK error.
4. Target exists: normal commit advances ticket/active values; pending higher branch does not disturb newer pending; older success committed-only update does not change revision and newer pending rollback/finalize still succeeds with original memory.revision.
5. Locking/concurrent delete-settle race: inspect FOR KEY SHARE deterministic order; test with concurrent delete/settle if practical no FK error/deadlock/lost S0.
6. Check docs note/tests; round-3 design constraints honored.

Run targeted suites (`test_sticky_concurrency3.py`, `test_sticky_concurrency2.py`, `test_sticky_review_fixes.py`, `test_connection_serving.py`, relevant e2e) and ruff/mypy if useful; do not run full suite (Integration verifier does). Output PASS/FAIL per item with severity, file:line, exact repro, suggested fix; list residual risks. Do not edit.