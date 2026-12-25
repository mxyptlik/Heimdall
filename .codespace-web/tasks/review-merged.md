Detailed plan — Task 5: Read-only code review of the merged backend and frontend surfaces.

Goal: independent read-only review of the merged `feat/connection-routing` branch after builder/integration/verifier work. Do NOT modify any repository file, do not commit or push, do not read `.env` or print secret values. You may run read-only shell commands and tests (tests may create ignored caches/temp DB rows only; do not change schema). You may inspect files/diffs/logs. If you find bugs, report them with evidence and suggested fixes; do not fix them yourself in this task.

Scope and checklist:
1. Backend merged integration:
   - `adapters.py` registry dispatches all 7 providers; Route key repr-safe; adapter modules auth/path/body cleanup/error classification/streaming sent event/look_up.
   - `connection_service.py`, `choosing.py`, `offer_catalog.py`, `offer_matching.py`: selection ordering, eligibility, auto_switch/named/sticky behavior, offer identity matching, model pricing/cost source, route base URLs/provider mismatch risks, workspace isolation.
   - `generate.py`, `calls.py`, `plan.py`, `ledger.py`, `costs.py`, `receipts.py`, `usage.py`: route dispatch, Plan fields/attribution, same-model pre-byte/unbilled failover, cost fallback and cost_source, ledger holds/cap/settle, fallback plan -> paid flag, streaming vs whole parity, legacy no-connections path.
   - `plan_usage.py`, `plan_routes.py`, `books.py`/`app.py`: background refresher lifecycle, endpoints/roles/isolation, no invented renewal times, error observation hooks, shutdown/no orphan tasks.
   - `connections.py`/`connection_routes.py`/`refresh.py`/`config.py`: encryption, roles, keyed refresh headers/redirect safety, 503 unavailable, no key leakage.
   - `leaving.py` + migrations `0016`–`0021`: erase/account deletion FK behavior, migration order/forward compatibility, embedder/reranker offer cleanup migration, scorecard/offer/reader removal consistency (770→708, kinds skip), no leftover embed/rerank routing.
2. Read `docs/connection-routing.md`, `docs/model-schema.md`, `docs/subscription-feasibility.md` if present; check claims against code and note inaccuracies (do not edit).
3. Frontend surfaces: `apps/web` workspace pages/actions/types compatibility with changed API shapes (receipts/usage/connections); existing nav/page tests; note that Connections page/prototype are being built in separate tasks (not present in this worktree) — don't flag their absence as a bug here; focus on existing frontend regressions/mismatches and API typing risks.
4. Run targeted read-only checks/tests if useful (backend targeted pytest suites; frontend typecheck if node_modules available) and report exact commands/results. Do not run container tests or full suite unnecessarily.
5. Final report: prioritized findings (P0/P1/P2), file:line evidence, why it matters, suggested fix; list of verified-good areas; explicit remaining limitations/gaps (e.g. connection-aware model choice, persisted plan refusals, sticky named models, model/provider controls not built yet as planned follow-ups).
