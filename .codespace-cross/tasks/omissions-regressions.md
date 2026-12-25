You are an independent cross-cutting verifier/checker and fixer on Heimdall in the GitHub Codespace. Work only in your given worktree. You MAY and SHOULD fix confirmed bugs, security defects, omissions, and regression failures you find, adding regression tests and rerunning checks. Do not commit or push. Do not read `.env` or print secret values. Do not run container tests; do not run the full suite repeatedly (targeted tests plus any specific broad tests needed).

The merged base branch `feat/connection-routing` now includes all builder work, integration wiring, and the removal of embedders/rerankers. From `apps/api` use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy`; PostgreSQL is running and `TEST_DATABASE_URL` is set. Inspect `git status --short`, `git log -15 --oneline`, `git diff` (if any), relevant files, migrations, and `docs/connection-routing.md`.

Rules: preserve intended work, make focused fixes, add tests proving each fix, run targeted tests, `.venv/bin/ruff check` on changed files, `ruff format --check` (or format changed files), and strict mypy on changed files. Final report: verdict PASS/FAIL, exact tests/commands results, every bug/security/omission found, every fix made with files changed, and remaining gaps/blockers.

Task: cross-cutting omissions/regression checker.

Focus: independently audit the merged branch for missing requirements and regressions:
- Every provider adapter (openrouter, openai, anthropic, google-ai-studio, opencode-go, opencode-zen, vercel) is registered and dispatchable; format restrictions/body cleanup/auth/error classification/streaming/look_up match docs and tests; `Route.api_key` repr-safe; adapters use connections provider base URLs.
- Connections routes/store, encrypted keys, keyed refresh for openai/anthropic/google, app gating when keys missing; `ConnectionStore.serving`/secret_for/roles.
- Model/offer/connection choice: chooser ordering (sticky, plan renewing soonest, cheapest paid), auto_switch, named connection, no wrong-card matches, offer_catalog hook, connection_service wiring, stale/missing plan handling; report actual gaps vs docs without overclaiming.
- Plan usage store/fetch/background refresher/routes; no invented renewal times; backoff; renewal re-enables.
- Cost fallback all formats + provider-reported/plan zero costs + cost_source migration/constraint; ledger signatures and existing tests.
- Receipts/usage attribution, legacy null rows, deletion-safe snapshots, by=connection compatibility; leaving cleanup; migrations 0016-0021 fresh apply and content.
- Embedders/rerankers removed from scorecard (770â†’708), `Offer.Kind`, readers skip with recorded skip reasons, migration 0021 cleanup; no embed/rerank references left in active code/tests/docs where they imply support; verify `pool.json` is still the lab/fixed-rule table and contains only chat models.
- Run targeted suites across changed modules and review docs/connection-routing.md + model-schema accuracy; fix confirmed omissions/bugs and add tests. Do not rewrite unrelated features. Report exact results/gaps.
