# Gateway load benchmarks (2026-09-24T15:53:09.800Z)

- Environment: Node v24.11.1 (V8 13.6.233.10-node.28), win32 10.0.19045 x64, Intel(R) Core(TM) i7-6600U CPU @ 2.60GHz x4, 8072 MB RAM (952 MB free at capture), vitest 4.1.8, PostgreSQL configured: true.

| Scenario | n | Failures | p50 | p95 | p99 | max | mean | wait p95 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| understanding-miss | 30 | 0 | 0.128 ms | 0.451 ms | 0.572 ms | 0.572 ms | 0.197 ms | 0.025 ms |
| understanding-hit | 200 | 0 | 0.052 ms | 0.123 ms | 0.153 ms | 0.345 ms | 0.063 ms | 0.006 ms |
| pinned-token | 500 | 0 | 0.028 ms | 0.056 ms | 0.087 ms | 0.291 ms | 0.032 ms | 0.005 ms |
| large-tool-catalog | 25 | 0 | 8.352 ms | 14.886 ms | 17.382 ms | 17.382 ms | 9.415 ms | 0.012 ms |
| long-context | 25 | 0 | 0.935 ms | 1.306 ms | 1.398 ms | 1.398 ms | 0.982 ms | 0.007 ms |
| burst-compose | 64 | 0 | 7.878 ms | 14.407 ms | 15.888 ms | 15.888 ms | 7.7 ms | 13.609 ms |
| multi-replica-duplication | 4 | 0 | 0.061 ms | 0.279 ms | 0.279 ms | 0.279 ms | 0.126 ms | 0.006 ms |
| deadline-abort | 5 | 0 | 15.196 ms | 17.636 ms | 17.636 ms | 17.636 ms | 14.617 ms | 0.03 ms |
| http-route-warm | 40 | 0 | 4.093 ms | 6.386 ms | 9.077 ms | 9.077 ms | 4.607 ms | 0.01 ms |
| http-burst | 32 | 0 | 19.26 ms | 182.648 ms | 192.706 ms | 192.706 ms | 46.797 ms | 0.075 ms |
| slow-client | 5 | 0 | 50.043 ms | 62.216 ms | 62.216 ms | 62.216 ms | 51.833 ms | 0.029 ms |
| stale-authorization | 1 | 0 | 9.527 ms | 9.527 ms | 9.527 ms | 9.527 ms | 9.527 ms | 0.009 ms |

## SLO proposals (derived, not launch gates)

- **understanding-miss**: alert when p99 exceeds 10 ms — 2x measured p99 (0.572 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **understanding-hit**: alert when p99 exceeds 10 ms — 2x measured p99 (0.153 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **pinned-token**: alert when p99 exceeds 10 ms — 2x measured p99 (0.087 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **large-tool-catalog**: alert when p99 exceeds 40 ms — 2x measured p99 (17.382 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **long-context**: alert when p99 exceeds 10 ms — 2x measured p99 (1.398 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **burst-compose**: alert when p99 exceeds 40 ms — 2x measured p99 (15.888 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **multi-replica-duplication**: alert when p99 exceeds 10 ms — 2x measured p99 (0.279 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **deadline-abort**: alert when p99 exceeds 40 ms — 2x measured p99 (17.636 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **http-route-warm**: alert when p99 exceeds 20 ms — 2x measured p99 (9.077 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **http-burst**: alert when p99 exceeds 390 ms — 2x measured p99 (192.706 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **slow-client**: alert when p99 exceeds 130 ms — 2x measured p99 (62.216 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **stale-authorization**: alert when p99 exceeds 20 ms — 2x measured p99 (9.527 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.

## Measured bottlenecks

- **http-burst** (p99 192.706 ms, max 192.706 ms): well below the T045 launch gate 500 ms; no optimization justified by this measurement
- **slow-client** (p99 62.216 ms, max 62.216 ms): well below the T045 launch gate 500 ms; no optimization justified by this measurement
- **deadline-abort** (p99 17.636 ms, max 17.636 ms): well below the T045 launch gate 500 ms; no optimization justified by this measurement

Optimization policy: Optimizations require a measured bottleneck from this report: cite the scenario, the percentile, and the run environment, then record the tradeoff. No production code changed in T046.
