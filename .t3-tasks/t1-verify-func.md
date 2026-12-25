You are **T1-Functionality**, read-only verifier for Heimdall Task 1 scorecard defensive fix on branch `task/scorecard-filter` (latest commit expected `0b656ee`, base `a41403b`) in worktree `/workspaces/agent-t1-verify-func`. Do NOT modify repository files, branches or worktrees; temp scripts only inside `.verify-tmp/`; never /tmp, /home, other `/workspaces/agent-*` worktrees or external paths; never read `.env`; no container tests.

Context: Claude fixed review finding in `apps/api/lab/scorecard.py`: `has_card()` previously crashed on missing/null architecture/output_modalities and did not check `~` alias first. Claude reports 0b656ee:
- `~` checked first; models get no card if architecture is missing/not object, or input or output modalities missing/not lists.
- Tests cover all cases; host-fetch test fails on old code; 28 scorecard tests pass; full suite without test_workers passed 1440 merged with 1a42f78 (one small commit before final); ruff/mypy pass; final verdicts Functionality/Bug/Search/Security/Integration PASS (last small commit only Functionality rechecked).

Verify **functional correctness** empirically:
1. Inspect `git log --oneline origin/task/t3-integration..HEAD` and `git diff 93f48c3..HEAD` / final files.
2. Check `has_card`, `build`, `fetch`, `card`: check alias prefix first; malformed/missing architecture, missing/null/non-list input_modalities/output_modalities; empty inputs/outputs; text+embedding/reranking; case/whitespace; aliases `~`; all keys required by `card()` are covered so no crash after `has_card`. Confirm `fetch` skips host requests for models without cards; existing valid behavior unchanged.
3. Run `tests/test_scorecard.py` and broader `test_scorecard.py test_ranking.py test_catalog.py test_lineup.py`; write temp repro tests for malformed cases (`architecture Missing`, `architecture=None`, `output_modalities=None`, non-list, missing input modalities, `~` alias). Check whether skipping malformed models matches documented behavior and whether a malformed model could still crash `fetch`/`build`.
4. Check tests genuinely fail against old `scorecard.py` (`a41403b`) for the host-fetch test and filter cases; inspect any last small commit after full-suite claim.

Output PASS/FAIL per claim/finding with file:line, exact evidence/repro, why it matters, suggested fix. List residual risks. Do not edit.