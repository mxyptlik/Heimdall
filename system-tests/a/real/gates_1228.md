# Combined checks for c4cfee9 on 2026-12-28 UTC

These checks used no provider credentials. Real provider evidence is in the separate agent, switch and auto reports.

- Web passed 329 tests in 35 files. Docs build, UI typecheck, web typecheck and lint passed.
- Old/new passed 16 checks using an archive of e5bde74 and the c4cfee9 worktree. The first setup stopped before comparison on a login 403. The fixture now supplies the hosted domain for its synthetic Workspace accounts.
- The comparison covered simultaneous old and new reads, mixed chats, model restrictions, malformed input, rollback, restart, usage accounting and log checks.
- API formatting, lint and mypy passed. One full run excluded container tests and reported 3,450 passed, one failed, 26 deselected and one warning. The warning text was not retained.
- The stall test reproduced alone with a TypeError before timing began. Its double lacked the request argument passed to Calls.whole. Only that double needed updating. At 938bd7a the isolated test passed, followed by 32 passes across test_early_checks.py and test_request_stall.py. No second full run.
