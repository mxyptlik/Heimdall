You are **Verify4-Session**, read-only verifier for Fix4b design reconciliation on Heimdall Task 3 branch `task/t3-fix4b-sticky` (`857057b`, based on `166add6`/`7065f99`) in worktree `/workspaces/agent-t3-verify4-session`. Do NOT modify repo files, branches or worktrees; temp scripts only inside `.verify-tmp/`; never /tmp, /home, other `/workspaces/agent-*` worktrees or external paths; never .env; no container tests.

Final design decisions:
- `Ledger.session` must be strict committed-only: filter `(written_by_request IS NULL OR committed_model IS NOT NULL)` BEFORE `ORDER BY array_position(...) LIMIT 1`; projection `CASE WHEN written_by_request IS NOT NULL THEN committed_model/effort/task/task_id/connection_id ELSE active END` (uniform CASE; no committed_model gate on task_id; no special exception exposing pending task_id when workspace has no connections / running task matches).
- `_WITH_BALANCE` and `Ledger.session` parity: fresh pending skipped; pending-over-committed returns committed values only including committed_task_id; multi-key fallback skips fresh pending first key to later committed key; legacy pending with committed_task_id NULL returns NULL not pending task id.
- `PreferenceStore.connection_for` stays CAS write anchor: anchors first existing key including fresh pending row, returns that key/revision, `before` = committed baseline or None (never pending connection); does NOT skip fresh pending keys; readers skip pending only.
- Existing `test_tasks.current_task` (and any test relying on pending visibility) must be updated to query `core.requests.task_id` or settle first, not weaken contract.
- Bug 4: no 0029/migration guessing; docs/test only for NULL committed_task_id upgrade edge.

Inspect `git log --oneline 7065f99..HEAD`, `git diff 7065f99..HEAD` focusing on `ledger.py`, `preferences.py` (if changed), tests `test_sticky_concurrency3.py`, `test_tasks.py`, `test_migrations.py`.

Verify empirically:
1. Fresh pending row (`Ledger.session`) returns None/next committed key, NEVER `model None/task_id pending`; even when workspace has no connections and a running request task matches session task_id; try to reproduce prior Fix4 visible exception.
2. Pending over committed returns committed model/effort/task/task_id/connection for all fields; parity with `PreferenceStore.with_balance`.
3. Multi-key: key1 fresh pending + key2 committed -> `Ledger.session` and `with_balance` return key2; `connection_for` anchors key1 with before=None and row revision; only fresh pending keys anchor first; key2 untouched; CAS takeover tests pass.
4. `test_tasks.py` updated appropriately; no test weakens committed-view contract; pending request task retrieval still works.
5. Existing sticky/concurrency/preferences/tasks tests pass (`test_sticky_concurrency3.py`, `test_tasks.py`, `test_preferences.py`, `test_sticky_concurrency2.py`, relevant e2e).

Run targeted tests + temp repros; do not run full suite (Integration verifier does). Output PASS/FAIL per item with severity, file:line, exact evidence, suggested fix; list residual risks. Do not edit.