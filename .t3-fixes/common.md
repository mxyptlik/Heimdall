
Rules for this run
- Work only in this worktree and on its current branch. Your earlier work is already committed here. Do NOT merge, rebase, or touch other worktrees or branches.
- Read AGENTS.md and docs/connection-routing.md first, then the files named above.
- For each numbered fix, write the test first, see it FAIL on the current code, then fix the code. Say in your summary which tests failed before.
- Smallest clear change. No new dependencies, no unrelated refactoring, no long comments. Delete code you make unnecessary.
- Never read .env files, never print environment variables or keys. The repository is public.
- Before finishing, from apps/api: `.venv/bin/ruff format --check src tests && .venv/bin/ruff check src tests && .venv/bin/mypy`, the targeted tests, then the full suite: `.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider -m 'not container' tests`. Do not run container tests.
- Update docs/connection-routing.md where behaviour changed, stating only what you verified.
- Commit with a clear message and push to origin on this same branch. End with a short summary: changes, tests and results, remaining risks. Report failures honestly.
