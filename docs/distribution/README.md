# Distribution readiness (T051)

Packaging, version matrix, data handling, and the publication gate. **Nothing
here is published:** public distribution requires the explicit project license
decision the founder reserved, plus release authorization.

## Artifacts and rehearsal results

| Artifact                      | Build                                                                               | Rehearsal (executed 2026-09-24)                                                                                                                                                                                                                                                                     |
| ----------------------------- | ----------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `@heimdall/sdk` tarball       | `pnpm --filter @heimdall/sdk pack` → `heimdall-sdk-1.0.0.tgz`                       | Installed with `@heimdall/contracts` tarball into a fresh project (`npm install <tgz> <tgz>`), then a local-server smoke test routed successfully, mapped a 404 to a typed error, and exited 0. Tarball contains only `dist/`, `README.md`, and `package.json` (no sources, tests, or source maps). |
| `@heimdall/contracts` tarball | `pnpm --filter @heimdall/contracts pack`                                            | Installed alongside the SDK tarball; required because both packages are `private` until the license decision.                                                                                                                                                                                       |
| Python wheel                  | `pip wheel ./sdk/python -w <dir> --no-deps` → `heimdall_sdk-1.0.0-py3-none-any.whl` | Installed into a fresh virtual environment; all 11 SDK tests pass against the installed wheel; wheel contains only the package plus `py.typed` (no tests, no local paths).                                                                                                                          |
| Connector tarball             | `pnpm --filter @heimdall/dsh-connector pack`                                        | Packs cleanly; `workspace:*` dependencies are rewritten to concrete versions. The package stays `private: true` (it embeds the upstream DSH integration surface and ships with the repo for now).                                                                                                   |
| Gateway image                 | `docker build -t heimdall-gateway .`                                                | **Blocked**: the local Docker engine is unavailable; Dockerfile/compose are authored and `.dockerignore` excludes the upstream DSH checkout, dependencies, build output, and development fixtures. Rehearse the build before any hosted use.                                                        |

Rehearsal notes: the SDK smoke test needs `connection: close` on Node 24/Windows
to avoid a libuv teardown assertion after `process.exit` (test-harness quirk,
not a client defect); SDK error mapping and stream semantics are additionally
pinned from both languages by `sdk/parity/`.

## Version matrix

| Component    | Supported / verified                                              |
| ------------ | ----------------------------------------------------------------- |
| Node.js      | 24.11.1 (repo engines: `>=24.11.1 <25`)                           |
| pnpm         | 11.19.0 (repo `packageManager`; engines `>=11`)                   |
| TypeScript   | 5.9.3                                                             |
| Python SDK   | `requires-python >=3.10`; verified on CPython 3.14.0, stdlib only |
| PostgreSQL   | 16 (migrations and rehearsals)                                    |
| vitest       | 4.1.8                                                             |
| TypeSafe Jev | `@typesafe-ai/sdk` 0.6.0, pinned model `jev-1.13.0`               |
| OpenRouter   | HTTP adapter (`https://openrouter.ai/api/v1`)                     |

## Data handling

- **Telemetry.** `/metrics` is a closed catalog with static label vocabularies
  (route templates, methods, status classes); tenant ids, prompts, keys, and
  model ids cannot enter labels. Process gauges only.
- **Retention.** Declared per deployment (`HEIMDALL_RETENTION_*`) and enforced
  by the operator job in `infra/README.md`.
- **Egress.** Completion and classifier egress are policy-controlled
  separately; denied classifier egress degrades safely without calling out.
- **Secrets.** Environment-only, never logged, never written to disk, and
  never echoed in errors; configuration failures print variable names only.
- **Feedback.** Outcome events carry caller consent and are stored for
  aggregation; they are not used for training without that consent.

## Error recovery

Every SDK call returns an explicit result; HTTP/transport failures are mapped
(shared parity fixture): parseable bodies win, `retryable` derives from status
(`>= 500`), timeouts are `DEADLINE_EXCEEDED` (504), cancellation is
`CANCELLED` (499), and transport failures are `PROVIDER_UNAVAILABLE` (502).
Streaming skips malformed frames and stops at `[DONE]`. Durable claim/attempt
rows survive restarts; the current limitation (HTTP idempotency is
per-process until the durable claim store is wired) is recorded in
`docs/security/threat-coverage.md`.

## Native and compatibility migration

- Native `/v1/routes` (dry-run), `/v1/invocations` (JSON or SSE), and
  `/v1/tools/select` are the primary contract.
- OpenAI-compatible `/v1/chat/completions` and `/v1/responses` translate to
  the native pipeline with explicit routing metadata; unsupported fields,
  modalities, and stateful options fail loudly rather than being ignored.
- Prepared-route workflow: prepare once, then invoke with the prepared token;
  routing state travels in the response and is echoed back on continuation.
- Migration path: start on compat endpoints with an explicit
  `{ policyRef, applicationProfile }`, then move to native endpoints to gain
  tool selection, budgets, and routing state.

## Seed data licenses and attribution

- `data/catalog/synthetic-profiles.v1.json` is synthetic data authored in this
  repository (no third-party rights); records are marked `fixture` and barred
  from production by `HEIMDALL_ALLOW_FIXTURE=false`.
- Evaluation dataset candidates (`evaluation/manifests/`) are licensed
  candidates under review; no dataset is selected or vendored yet, and paid
  experiments remain gated.
- The upstream `deepseek-harness` checkout is a reference integration pinned
  by commit `ddefc45`, excluded from distributed artifacts (`.dockerignore`,
  workspace boundaries) and never relicensed by this repository.

## SBOM snapshot (runtime dependencies)

Regenerate with `pnpm licenses list` (Node) and `pip show` (Python); versions
below are from the workspace manifests at commit `403029e`.

| Artifact       | Runtime dependencies                                                                                     |
| -------------- | -------------------------------------------------------------------------------------------------------- |
| Gateway        | `@heimdall/contracts` (workspace), `@typesafe-ai/sdk` 0.6.0, `ajv` 8.20.0, `fastify` 5.12.5, `pg` 8.23.0 |
| TypeScript SDK | `@heimdall/contracts` (workspace)                                                                        |
| Python SDK     | none (stdlib only)                                                                                       |
| DSH connector  | `@heimdall/contracts`, `@heimdall/sdk` (workspace)                                                       |

## Publication gate

Do not publish, tag, or push release artifacts. The project license decision is
reserved by the founder; distribution documentation, version matrix, and
rehearsals are ready so publication can proceed once that decision is recorded
and release authorization is given.
