# Gateway load benchmarks (2026-09-24T15:15:10.187Z)

- Environment: Node v24.11.1 (V8 13.6.233.10-node.28), win32 10.0.19045 x64, Intel(R) Core(TM) i7-6600U CPU @ 2.60GHz x4, 8072 MB RAM (1154 MB free at capture), vitest 4.1.8, PostgreSQL configured: true.

| Scenario | n | Failures | p50 | p95 | p99 | max | mean | wait p95 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| understanding-miss | 30 | 0 | 0.251 ms | 0.914 ms | 1.129 ms | 1.129 ms | 0.375 ms | 0.036 ms |
| understanding-hit | 200 | 0 | 0.099 ms | 0.224 ms | 0.444 ms | 0.764 ms | 0.123 ms | 0.013 ms |
| pinned-token | 500 | 0 | 0.051 ms | 0.121 ms | 0.207 ms | 0.521 ms | 0.064 ms | 0.01 ms |
| large-tool-catalog | 25 | 0 | 9.628 ms | 17.643 ms | 19.679 ms | 19.679 ms | 10.098 ms | 0.016 ms |
| long-context | 25 | 0 | 0.925 ms | 1.302 ms | 1.661 ms | 1.661 ms | 0.979 ms | 0.008 ms |
| burst-compose | 64 | 0 | 7.155 ms | 18.142 ms | 20.347 ms | 20.347 ms | 8.264 ms | 13.786 ms |
| multi-replica-duplication | 4 | 0 | 0.085 ms | 0.478 ms | 0.478 ms | 0.478 ms | 0.189 ms | 0.014 ms |
| deadline-abort | 5 | 0 | 4.923 ms | 17.45 ms | 17.45 ms | 17.45 ms | 7.678 ms | 0.021 ms |
| http-route-warm | 40 | 0 | 6.594 ms | 9.002 ms | 9.372 ms | 9.372 ms | 6.698 ms | 0.016 ms |
| http-burst | 32 | 0 | 32.118 ms | 274.981 ms | 280.473 ms | 280.473 ms | 69.632 ms | 0.143 ms |
| slow-client | 5 | 0 | 50.949 ms | 65.195 ms | 65.195 ms | 65.195 ms | 52.972 ms | 0.018 ms |
| stale-authorization | 1 | 0 | 10.376 ms | 10.376 ms | 10.376 ms | 10.376 ms | 10.376 ms | 0.016 ms |

## SLO proposals (derived, not launch gates)

- **understanding-miss**: alert when p99 exceeds 10 ms — 2x measured p99 (1.129 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **understanding-hit**: alert when p99 exceeds 10 ms — 2x measured p99 (0.444 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **pinned-token**: alert when p99 exceeds 10 ms — 2x measured p99 (0.207 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **large-tool-catalog**: alert when p99 exceeds 40 ms — 2x measured p99 (19.679 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **long-context**: alert when p99 exceeds 10 ms — 2x measured p99 (1.661 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **burst-compose**: alert when p99 exceeds 50 ms — 2x measured p99 (20.347 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **multi-replica-duplication**: alert when p99 exceeds 10 ms — 2x measured p99 (0.478 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **deadline-abort**: alert when p99 exceeds 40 ms — 2x measured p99 (17.45 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **http-route-warm**: alert when p99 exceeds 20 ms — 2x measured p99 (9.372 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **http-burst**: alert when p99 exceeds 500 ms — measured p99 280.473 ms is at or above half the T045 launch gate 500 ms; alert at the gate and treat the scenario as an optimization candidate.
- **slow-client**: alert when p99 exceeds 140 ms — 2x measured p99 (65.195 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.
- **stale-authorization**: alert when p99 exceeds 30 ms — 2x measured p99 (10.376 ms) rounded up to 10 ms; the T045 launch gate 500 ms remains the hard ceiling.

## Measured bottlenecks

- **http-burst** (p99 280.473 ms, max 280.473 ms): approaching the T045 launch gate 500 ms; optimization candidate if it regresses further
- **slow-client** (p99 65.195 ms, max 65.195 ms): well below the T045 launch gate 500 ms; no optimization justified by this measurement
- **burst-compose** (p99 20.347 ms, max 20.347 ms): well below the T045 launch gate 500 ms; no optimization justified by this measurement

Optimization policy: Optimizations require a measured bottleneck from this report: cite the scenario, the percentile, and the run environment, then record the tradeoff. No production code changed in T046.
