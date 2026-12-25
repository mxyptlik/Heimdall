You are an independent verifier/checker on Heimdall in the GitHub Codespace. Do not modify any repository file, do not commit or push, and do not read `.env` or print secret values. Work in the builder worktree given below. The builder's exact task is in `/workspaces/tasks/connection-routes-refresh.md`; read it first, plus `git status --short`, `git diff`, and any new untracked files.

Verify three things:
1. Functionality/correctness: compare the implementation with the builder task and `docs/connection-routing.md`; read the code closely for edge cases and logic bugs; run the targeted test file(s), `ruff check` on changed files, `ruff format --check`, and strict mypy. Run extra read-only Python probes if useful to try to break it (no file edits).
2. Security/safety: secrets/API keys never logged or returned; auth headers correct; URL/redirect safety; untrusted input validation; error classification is conservative (ProviderRefused only when certainly unbilled); no unsafe defaults or data leakage; workspace isolation/roles where applicable.
3. Test quality: tests assert meaningful behaviour, cover failure and security cases, use stand-ins only (no live keys), and are not trivial/skipped.

Do not run container tests. Do not fix issues yourself. Return a clear verdict: PASS, PASS WITH FINDINGS, or FAIL, with exact file/line evidence, exact commands and result lines, concrete bugs/security findings, and fixes needed. Keep the final report concise.

Worktree: /workspaces/agent-connection-routes-refresh (replace accordingly below).

Focus: owner/admin-only writes vs member reads; workspace isolation; API key never returned/logged; ciphertext encrypted at rest; 503 when secret absent; duplicate 409; validation; disabled excluded; keyed auth headers; missing-key failure; no cross-host key forwarding on redirect; app source gating.
