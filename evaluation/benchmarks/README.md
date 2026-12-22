# Gateway load benchmarks (T046)

Repeatable benchmark scenarios over the real gateway modules, run keyless
(fake judge, synthetic catalog) with PostgreSQL scenarios gated on
`TEST_DATABASE_URL`. The committed report is a recorded run on the machine and
toolchain it names; regenerate with `UPDATE_BENCHMARKS=1`.

## Scenarios

| Scenario                    | What it measures                                                                                                                                        |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `understanding-miss`        | Feature extraction with a cold cache entry per unique task (Jev call per task).                                                                         |
| `understanding-hit`         | Warm-cache extraction: one judge call total across 200 recorded hits.                                                                                   |
| `pinned-token`              | Prepared-token mint and verification (no provider work).                                                                                                |
| `large-tool-catalog`        | Route composition over 200 tools with large schemas.                                                                                                    |
| `long-context`              | Route composition over 200 messages of long context.                                                                                                    |
| `burst-compose`             | 64 compositions at concurrency 16, with queue wait and service time attributed separately.                                                              |
| `multi-replica-duplication` | Two independent replicas: both miss once, then both hit — duplication cost measured, not hidden.                                                        |
| `deadline-abort`            | Understanding degrades within the deadline instead of hanging (deadline-respecting judge).                                                              |
| `http-route-warm`           | Full HTTP route pipeline with a warm feature cache.                                                                                                     |
| `http-burst`                | 32 HTTP routes at concurrency 8 through the full server.                                                                                                |
| `slow-client`               | Real socket client pausing reads for 30 ms per response; heap delta recorded.                                                                           |
| `stale-authorization`       | Warm cache plus a catalog snapshot that removes the previous candidate: the next route must not serve it (refusal is acceptable; stale service is not). |

## Regenerate

```sh
$env:TEST_DATABASE_URL='postgresql://postgres@127.0.0.1:5434/heimdall_test'
$env:UPDATE_BENCHMARKS='1'
pnpm --filter @heimdall/gateway exec vitest run test/load-benchmarks.test.ts
```

## Rules the suite enforces

- **No hidden failures.** Every attempt is recorded (`attempted = recorded +
warmups`); any failure fails the report invariants with the exact scenario
  and message. Skipped scenarios must carry a reason and record nothing.
- **Environment and versions.** The report names Node/V8, OS release, arch,
  CPU model and count, memory, vitest version, and whether PostgreSQL was
  configured, so percentiles are attributable.
- **Cache warmth never authorizes stale work.** After warming the cache, a
  catalog change that removes the routed candidate is observed on the next
  request: either a different candidate is chosen or the request is refused
  (`NO_ELIGIBLE_MODEL`); serving the removed candidate fails the test.
- **SLO proposals are derived.** Alert thresholds are 2x measured p99 rounded
  up to 10 ms, capped at the T045 launch gate; each proposal records its
  derivation.
- **Optimization follows measurement.** The report lists the top measured
  p99 scenarios; optimizations must cite a scenario and number from the
  report and record their tradeoff. T046 changed no production code.

## Reading the numbers

Windows timer granularity (~15 ms) is visible in the `deadline-abort`
scenario; queue wait and service time are reported separately for burst
scenarios; PostgreSQL-backed scenarios include connection-pool effects from
the full server path. The committed report is one run, not a guarantee —
re-run on the target machine before drawing SLO conclusions.
