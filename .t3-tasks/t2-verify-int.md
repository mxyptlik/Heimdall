You are **T2-Integration**, read-only integration/full-suite verifier for Task 2 / P1-1 provider-offer fact enrichment on branch `task/provider-fact-enrichment` at `afc93bb` in worktree `/workspaces/agent-t2-verify-int`. Do NOT modify repo files, branches or worktrees; temp scripts only inside `.verify-tmp/`; never /tmp, /home, other `/workspaces/agent-*` worktrees or external paths; never .env; no container tests; no real provider keys.

Context: Claude's branch `task/provider-fact-enrichment` @ `afc93bb` implements owner-approved provider fact enrichment:
- Prices only from model-prices.com; models.dev cross-check only (absent or >4x apart => not used) and fills limits/abilities; no trusted price = model not used; last good prices <=7 days then stop + error-log alert; existing offer tables/no migration; raw provider rows filled at read time.
- Matching fixed provider map + exact id, no fuzzy fallback; Anthropic strict rule `claude-opus-5-6` -> `anthropic/claude-opus-5.6`, exactly one card, offer.id unchanged, dated ids unmatched.
- Scope allowed files + new test file; direct OpenAI priced models Responses-only until chat fix; 1h cache bug outside scope.
Claude says Bug search and Integration passed; Security, Functionality and full test still going; **one test has failed so far (not yet identified)**; branch NOT READY TO MERGE. User says both Task1/Task2 branches combined cleanly with t3-integration `7065f99` without conflicts.

Tasks:
1. Inspect `git log --oneline origin/task/t3-integration..HEAD`, `git diff origin/task/t3-integration..HEAD`; verify branch commit afc93bb and changed files/scope; check merge cleanliness with `origin/task/t3-integration` at `7065f99` (merge-tree/read-only); check base contains required files/no conflicts.
2. Run static checks from apps/api: `.venv/bin/ruff format --check src tests`, `.venv/bin/ruff check src tests`, `.venv/bin/mypy`.
3. Run the **full non-container backend suite** on this branch including `test_workers.py`: `.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider -m "not container" tests`. Report exact totals/pass/fail/deselected; identify failing test(s), determinism, rerun failures isolated; attempt to determine which test Claude saw fail.
4. Check migrations unchanged/0027/0028 etc; legacy zero-connection path; web types/build unaffected (no web change expected; don't install node_modules unless needed).
5. Verify branch's tests genuinely run new Task 2 paths and no unrelated tests skipped; check docs/README consistency; final verdict merge-readiness (independent check only; merge only after Claude says ready + owner OK).

Output PASS/FAIL per finding with severity, file:line, exact command output/evidence, suggested fix; exact full-suite totals; clear verdict. Do not edit.