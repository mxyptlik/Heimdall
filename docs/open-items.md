# Open items before an MVP on Railway

Written 2026-12-26. Checked by reading the code of `task/t3-integration` (`e78b01f`, the merged line) and the queued branches. No tests, builds or servers were run for this list. "Not verified" says where reading was not enough.

Status: **done** (merged), **queued** (on a branch, waiting for a round to merge), **open**, **dropped**. MVP: does an MVP on Railway need it: **yes**, **nice**, **no**.

Queued rounds: **R3** = `17d2e57`. **R4** = `task/next-combined-4` (`9d332f5`, not yet pushed at the time of writing). **R5** = `task/judge-shadow` (still changing).

## What blocks the MVP

1. Merge R3 and R4. R4 holds two security fixes (items 1 and 2) that the merged line does not have.
2. Choose what Railway deploys. `master` is 301 commits behind the merged line.
3. Make the website deployable. Only the API has a container; the console has no deploy setup.
4. Set up and try real Google sign-in. It has only met a stand-in, and without it there is no console.
5. Set the Railway settings by their real names (items 62 to 66) and turn on database backups.
6. Run the planned system test. No case in `docs/test-library.md` is ticked, and the image build for the merged code is not confirmed.
7. Make at least one real call to each provider you will offer. Most adapters have never made one.

## A. Queued rounds

1. A second key in one workspace, repeating another key's `Idempotency-Key` and body, can get the other's stored answer. From: test-library review. Status: queued (R4, `5990407`). MVP: yes.
2. A server restarting with an old `HEIMDALL_API_KEY` can bring back a revoked key and old limits. From: test-library review. Status: queued (R4, migration 0040). After it, going back to an earlier key value stops the server from starting: always set the current or a new key. MVP: yes.
3. Deadlock when a connection is deleted while a request settles. From: checker (queue item 48). Status: queued (R3). MVP: yes.
4. Request handling stalls the server and uses much processor time with large workspace model lists (items 41, 44, 45, and the gap left by 16). From: code review. Status: queued (R3). MVP: yes.
5. Small requests can wait behind large ones in the two-thread pool (item 49). From: checker. Status: dropped, judged not worth it; R3's request-CPU change has a test for it (not run here). MVP: no.
6. Models only a workspace list holds get no score-file scores (item 16). From: backlog. Status: queued (R3). MVP: nice.
7. Database upgrades are cut off by the 10-second statement limit. From: old/new check. Status: queued (R3: no statement limit for migrations, 10-second lock wait). A fresh MVP database is not affected. MVP: nice.
8. Settings screen: keep a decision model that is no longer allowed; "1 models" wording. From: browser checklist. Status: queued (R3). MVP: nice.
9. Evidence report by task kind and model. From: queue. Status: queued (R4). It has no console screen. Any member may read it; 1.5 to 1.8 s at 300,000 rows (branch notes, not re-measured). MVP: nice.
10. Failed provider model lists only reach the log (item 43). From: queue. Status: queued (R4). MVP: nice.
11. `/v1/models` recomputed each time (item 46). From: code review. Status: queued (R4). MVP: nice.
12. Judge of finished answers, stage 2, off by default. From: owner decision. Status: queued (R5). The last privacy recheck result was not seen. MVP: no.
13. Judge secret filter can miss some forms of secret. From: privacy checker. Status: open (disclosed risk; several forms fixed). MVP: no while the judge is off.
14. Judge: no zero-retention flag is sent, only "data collection denied"; the host name was not checked against the provider; its pause is per process; restricted keys need the provider and host allowed. From: builder notes. Status: open. Nothing was tested live. MVP: no.
15. Judge figures have no console screen. From: builder notes. Status: open. MVP: no.
16. The judge design file (`docs/design-outcome-judge.md`) is only on `task/judge-design`. Status: open. MVP: no.

## B. Open: product and code

17. A chat moved by an older server during an update can return to its earlier connection. From: checker study. Status: dropped from R3 (the fix could move one chat onto another's connection, and was reverted). Only during mixed-version running. MVP: no.
18. Two unnamed conversations opening with the same words can share or swap a model or connection once. From: red team, checkers. Status: open (known limit). Clients can send `Heimdall-Session`. MVP: no.
19. Wrong API keys are not slowed down. From: red team. Status: open (no limiter in the code). MVP: nice.
20. The task reader gets request text with no removal of secrets, and allows provider data collection. From: architecture v2, API README. Status: open (off unless `HEIMDALL_TASK_READER` is set). MVP: yes if you turn it on; otherwise no.
21. The request log grows without limit; only stored answers are cleared, and rows go only when a workspace is deleted. From: this review. Status: open. MVP: nice (watch database size).
22. `/healthz` does not check the database. From: `docs/ci-cd.md`. Status: open. MVP: nice.
23. A positive provider balance is never compared with a request's cost; grant credits are only shown (item 23). Status: open, needs owner decision. MVP: no.
24. With the own-key limit on, plan calls also pass the key limit and the workspace cap; a plan charging your balance can go past the limit. From: checker, owner's "never block plan calls". Status: done as decided; `HEIMDALL_OWN_KEY_SPEND` is off by default. MVP: no.
25. `auto` never picks models only your own connection offers (item 30). Status: open, owner decision; current behaviour is "no". MVP: no.
26. No operator web pages; no console button for "try the plan now". From: API README, routing doc. Status: open. MVP: no.
27. Unsupported: sound, video, provider-run tools, stored conversations, uploaded file ids, token counting, `anthropic-beta`. From: API README. Status: open by design. MVP: no.
28. No image or file has been sent to a real provider; the Open Responses test suite has not been run. From: API README. Status: open. MVP: nice.
29. Closing a non-streamed call does not stop the provider call; its cost is recorded. Status: by design. MVP: no.
30. Choosing values (pass mark, closeness, effort cost) are guesses; savings and quality are not proven. From: brain.md. Status: open. MVP: no, but do not claim savings.
31. One server chooses about 10 times a second on two cores, then skips the reader or says busy (measured 2026-12-24, before later speed work). Status: open; load test planned. MVP: nice.
32. Each server process opens up to 10 database connections and keeps model rests in its own memory. Status: by design; size workers and replicas to the database. MVP: yes (configuration).
33. Publish a shared score file and choose its sources (item 28). Status: open, owner decision; fetch is off unless `HEIMDALL_SCORES_URL` is set. MVP: no.
34. Score file reader: a named pipe blocks; padding and error details minor faults. From: checker. Status: open. MVP: no.
35. Backup warning ignores key restrictions and temporary rests (follow-up to item 39). From: checker. Status: open. MVP: no.
36. Mixed old and new servers can show one false "someone else saved" conflict. From: checker. Status: open, only during updates. MVP: no.
37. A server older than the reader setting ignores "off" during a rolling update. From: checker. Status: open, update only. MVP: no for a first deploy.
38. Two timing tests can fail on a loaded machine (item 40, list-stall). From: suite runs. Status: open. MVP: no.
39. Web lint tools were never set up (item 25). Status: dropped (needs new packages, owner decision). MVP: no.
40. Own predictor (item 33). Status: open, needs outcome data. MVP: no.
41. Judge from the next request's signs misses most failures; learning needs real results. From: brain.md. Status: open. MVP: no.
42. Prices, scores and uptime in the built-in scorecard do not update by themselves. From: API README. Status: open (provider offer lists do refresh). MVP: nice.

## C. Never tried for real

43. Real Google sign-in. Status: open. MVP: yes.
44. Real invitation email. Status: open. MVP: nice (the reply says when no email went out).
45. Direct OpenAI, Anthropic, OpenCode and Vercel serving and plan-usage endpoints with real keys (item 29). A small Google check passed. Status: open, live tests planned within the $5 limit. MVP: yes for each provider offered.
46. What cost OpenCode reports while billing your balance. Status: not verified. MVP: no unless OpenCode is offered.
47. Screens in a real browser on the current code; checklist on `task/screen-checklist` (not merged). Status: open. MVP: yes.
48. Nobody outside the project has used the pages (`docs/try-out-guide.md`). Status: open. MVP: nice.
49. Container tests and image build for the current code (run only in GitHub on `master`, pull requests or by hand). Status: not verified. MVP: yes.
50. Backup and restore. Status: open, planned. MVP: yes.
51. Final system test, `docs/test-library.md`, including the gaps listed in `docs/test-library-gaps.md`. Status: queued after the last merge. Check its queued-work notes and migration numbers against what finally merges. MVP: yes.

## D. Deploying on Railway

Railway behaviour below is from general knowledge of the platform and was not checked against its current documentation.

52. Which branch to deploy; merging into `master` or `feat/connection-routing` needs the owner (item 32). Status: open. MVP: yes.
53. API container: `apps/api/Dockerfile` exists, runs `python -m heimdall_api` and listens on all IPv4 addresses, port 8080. Set the Railway root directory to `apps/api`; there is no Railway config file. Status: open (configuration). MVP: yes.
54. Migrations run by themselves at startup, one server at a time under a lock, and only go forward. Status: done. MVP: yes.
55. Website: no Dockerfile or Railway config. It is a pnpm workspace needing Node 24; build the workspace packages before the site; it reads `content/docs` from two folders above `apps/web` when running, so ship the whole repository. Status: open. MVP: yes.
56. Website start script fixes port 3000 and ignores `PORT`. Set the service port to 3000 or use another start command. Status: open. MVP: yes.
57. `HEIMDALL_API_URL` must be set both when building and running the website, or sign-in and model pages point at the wrong place. Status: open (configuration). MVP: yes.
58. The API needs its own public address for agents: set `HEIMDALL_AGENT_URL` on the website (and `HEIMDALL_SITE_URL`). Status: open (configuration). MVP: yes.
59. If the website reaches the API over Railway's private network, IPv6 may be needed (`HEIMDALL_HOST=::`). Status: not verified. MVP: yes to check.
60. Health check: point Railway at `/healthz`; the Dockerfile's own check is probably ignored. Status: open (configuration). MVP: nice.
61. Stop grace: the API allows 60 s for running calls; give at least 75 s before it is killed. Status: open (configuration). MVP: nice.
62. Port: the API reads `HEIMDALL_PORT`, not `PORT`. Set both to 8080. MVP: yes. Status: open (configuration).
63. Database: the API reads `HEIMDALL_DATABASE_URL`, not `DATABASE_URL`; PostgreSQL 16 is what it was tested on. Status: open (configuration). MVP: yes.
64. Required or it will not start: `HEIMDALL_DATABASE_URL`, `HEIMDALL_API_KEY` (24+ characters), `HEIMDALL_WORKSPACE_ID`, `HEIMDALL_CAP_USD`, `OPENROUTER_API_KEY`. Status: open (configuration). MVP: yes.
65. Needed for the console: `HEIMDALL_GOOGLE_CLIENT_ID`, `HEIMDALL_GOOGLE_CLIENT_SECRET`, `HEIMDALL_PUBLIC_URL` (the website's https address, no path), `HEIMDALL_OPERATOR_KEY`. In Google, register `<PUBLIC_URL>/auth/callback`. Status: open. MVP: yes.
66. `HEIMDALL_CONNECTION_SECRET` (32+ characters) is needed for workspaces to add their own provider keys. Keep a safe copy: there is no rotation, and losing or changing it makes stored keys unreadable. Status: open. MVP: yes.
67. Optional: `HEIMDALL_SIGN_UP_CAP_USD` (lets anyone sign up and spend your money; leave unset), `HEIMDALL_SMTP_HOST`, `HEIMDALL_SMTP_PORT`, `HEIMDALL_SMTP_USERNAME`, `HEIMDALL_SMTP_PASSWORD`, `HEIMDALL_MAIL_FROM`, `HEIMDALL_WORKERS`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`. Status: open. MVP: nice.
68. Outgoing SMTP may be blocked on cheaper Railway plans. Status: not verified. MVP: nice.
69. Database backups: nothing in the repository makes them; turn them on in Railway and try a restore. Status: open. MVP: yes.
70. No automatic deploy job; image publishing is by tag or by hand. Status: open. MVP: no.
71. GitHub settings from `docs/ci-cd.md` (protect `master` and release tags, read-only workflow token, Dependabot alerts, secret scanning). Status: not verified. MVP: nice.

## E. Website, legal, repository

72. Legal pages say they are drafts no lawyer has checked. Status: open. MVP: yes if outsiders sign up.
73. No licence file. Status: open, owner decision. MVP: nice.
74. Support is only a link to public GitHub issues; no private way to report a security problem. Status: open. MVP: nice.
75. Check that privacy and trust pages match what is deployed (task reader, own connections, judge). Status: not verified. MVP: yes.
76. Two Dependabot branches are unmerged (image tool; Python packages with much wider version ranges). Status: open. MVP: no.
77. Old side branches in this public repository hold agent prompts and history that were never reviewed for private data. Status: open; deleting needs the owner. MVP: yes to check.
78. Development database holds many leftover test databases. Status: open; ask before deleting. MVP: no.
79. A prototype component for connection controls is still in the web source. Status: open. MVP: no.

## F. Done and merged

Each was checked as present in the merged line by its commit or code; behaviour was not re-run.

80. Task 3 connection routing, scorecard filter and hardening, provider facts, Claude cache-write price, connection order and per-model off. MVP: yes.
81. Google billing of thinking tokens and the Google auth header. MVP: yes.
82. Long provider list paging; new models appearing by themselves. MVP: nice.
83. Retry-After and cooldown per workspace; unavailable or retired models; moving back to a renewed plan. MVP: yes.
84. Plan-used-up wording, OpenCode usage trigger, usage "as of" times. MVP: nice.
85. Own model lists, listing and picking them (queue items 1, 17, 20). MVP: yes.
86. Bounded memory for provider replies and downloads; 32 MB price-file limit and price alerts (log only). MVP: yes.
87. Refusals rest no more than they speak about (items 3, 4, 18). MVP: yes.
88. Items 5 to 15: balance polling, web controls, key dialog labels, reader choice, default price, operator route, score loading and download. MVP: nice.
89. Items 19, 21, 22, 24: session memory, hidden-model list kept, routing and key controls, routing doc. MVP: nice.
90. Own-key spending limit (items 27, 42). MVP: nice.
91. Items 34 to 39: OpenCode payment errors, admin reorder conflicts, removed saved connection, false save conflict, new-model label, backup warning. MVP: nice.
92. Item 47: own-model screens. MVP: nice.
93. Item 26, Vercel long-prompt threshold: checked, no change needed. MVP: no.
94. Item 50, request processor time: see item 4 (queued, not merged).

## G. Dropped

95. `task/t2-fixes`: dropped, it lost the Claude one-hour cache price. Its extra limits on odd price lists were not carried over. MVP: no.
96. The one-test-call gate on own-key spending (`task/combined-candidate-9`): dropped for "never block plan calls". MVP: no.
97. The old TypeScript server, console packages and their task cards (billing, support, password sign-in, SDK publishing): removed 2026-12-24, kept at tag `old-typescript`. MVP: no.
98. `docs/redesign.md`, `docs/build-plan.md` later phases, agent-task routing and the paid model comparison (item 31, architecture steps 6 to 9): proposed or unfinished, stopped by the feature freeze. MVP: no.
99. Company-wide blocking, account-level settings, per-member spend limits: dropped or never needed. MVP: no.

## Unmerged branches

Compared with `task/t3-integration`. "Contained" means its new files and test names are present there; lines were not compared one by one.

| Branches | Holds | Still matters |
| --- | --- | --- |
| `next-combined-3`, `combined-candidate-15` | R3, and its earlier form | Merge `next-combined-3`; the candidate still has the reverted fix, so do not merge it |
| `next-combined-4`, `two-claims`, `evidence-report`, `list-failures`, `models-cpu` | R4 and its parts | Yes, through `next-combined-4` only; the parts still carry migration 0038 |
| `judge-shadow`, `judge-design` | R5 and the design | Yes for R5 |
| `matching-stall`, `request-cpu`, `own-list-scores`, `list-resolve-cost`, `delete-deadlock`, `screen-fixes` | Parts of R3 | No, after R3 |
| `session-old-move` | The reverted session fix | No |
| `test-library` | Test cases, gap review, this file | Yes (documents). Take only `docs/` |
| `screen-checklist` | Browser checklist | Nice; written for an older commit |
| `new-models-plan` | A plan document | No |
| `bounded-download`, `bounded-replies`, `fix-*`, `lists-picking`, `new-models-e2e`, `next-base`, `own-catalog-v1-models`, `own-model-listing`, `score-wiring`, `web-connection-controls`, `web-routing-controls` | Work merged later in another form | No (contained, apart from a few replaced tests) |
| `adapter-registry-integration`, `connection-routing-integration`, `cost-fallback-integration`, `database-leaving-fix`, `docs-routing-update`, `offer-matching-integration`, `plan-usage-integration`, `receipts-usage-wiring`, `verify-*`, `frontend-*`, and local `adapter-*`, `plan-usage`, `routing-chooser`, `offer-card-guard`, `connection-routes-refresh`, `receipts-usage-connections` | The first connection-routing build | No new files missing; not compared line by line |
| `combined-candidate-9`, `t2-fixes` | See items 95 and 96 | No |
| `t3-prompts`, `t3-fix-prompts`, `t3-agent-history`, `claude-takeover`, `cloud/tasks`, `tmp/*` | Agent briefs and history | Not for the product; see item 77 |
| `dependabot/*` | Version bumps | Later |
| local `pm/*-gate` | Temporary test merges | No |
