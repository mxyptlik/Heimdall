You are **Verify-C**, a read-only fix verifier for Heimdall Task 3 in worktree `/workspaces/agent-t3-verify-c`. The worktree is checked out at the merged integration commit containing all four fix branches (A sticky, B routing, C controls, D plan/docs) on top of Task 3 `09feee2`.

Rules: do not modify repository files, do not commit/push/merge, do not touch other worktrees. Put temp scripts/logs inside your own worktree (`.verify-tmp/`); never read/write `/tmp`, `/home`, other `/workspaces/agent-*` worktrees or external paths (permission rejections abort runs). Never read `.env` or print secrets. Use temp PostgreSQL databases; never container tests.

Read `AGENTS.md`, `brain.md`, `docs/architecture-v2.md`, `docs/connection-routing.md`, inspect `git diff 09feee2..HEAD` focusing on `preferences.py`, `keys.py`, `model_tree.py`, `connection_policy.py`, `access.py`.

Verify each Fix C finding is genuinely fixed and tested, with concrete repros:
1. **Partial routing PUT preserves privacy/blocks**: saved preferences with `no_training=True` and `blocked={...}`; a policy-only PUT (e.g. `connection_mode`/`connection_targets`/pin only, omitting `no_training`/`blocked`/`setting`) must keep `no_training=True`, saved `blocked`, and saved `setting`. Explicit fields still replace. Verify through direct `Choice.resolve` and real preference routes if possible; check old reset tests updated and regression tests present.
2. **Selection list bounds / CPU DoS**: `Choice.models`, `makers`, `families` (and targets where relevant) reject oversized lists before expansion with 400; `family_matches`/`expand_selection` build indexes once per call and dedupe parents; large repeated families no longer take seconds; model tree expansion/warnings still correct; unreachable duplicate warning loops removed/resolved (`model_tree.py:174-191`). Run oversized-selection tests and maybe a quick timing probe.
3. **Key save validation respects blocked models**: workspace `blocked` model (and blocked base affecting a variant, e.g. blocked `x` while selecting `x:free`) must be rejected when creating/updating a key; allowed subset still accepted; key options `/keys/options` and save validation agree. Test via real routes or `Keys._check_workspace` + options.
4. **Malformed stored `connection_targets` fails closed**: `read_targets` distinguishes empty `[]` from malformed stored JSON; malformed stored key targets must not broaden key narrowing to workspace policy; malformed workspace policy fails closed; valid empty stays unrestricted within workspace. Add/confirm negative tests.
5. **Key `connection_mode` semantics**: create/patch `connection_mode="only"` without non-empty targets → 400 (not silently inherit); explicit `connection_mode="any"` clears previously stored targets (and shows `inherit`); `prefer` still rejected; `show_key` consistent. Test create + patch.
6. **Unreachable model_tree warning behavior** is coherent (no dead loops).

Run: `cd apps/api && .venv/bin/ruff check src tests && .venv/bin/mypy`; targeted suites (`test_preferences.py`, `test_keys.py`, `test_routing_controls.py`, `test_connection_policy.py`, `test_model_identity.py`, policy tests, new fix tests) + repro scripts. Do NOT run full suite (Int reviewer runs it).

Output PASS/FAIL per finding with severity for failures, file:line, exact repro output, why it matters, suggested fix. List residual risks.
