# Classifier calibration classifier-fixture-2026-09-24

- Status: **fixture-provisional** (fixture); generated at 2026-09-24T00:00:00.000Z.
- Dataset: classifier-cases.v1 (sha256 d2b0be6aa6624a23…), engine typesafe-jev, model jev-1.13.0, projector v1.
- Fixture-derived calibration. Thresholds are provisional and must not be represented as live classifier accuracy; run the credentialed live calibration before enabling them in production.
- Cases: 133 across 8 questions and 4 language slices.

## Thresholds

| Question | Kind | Cases | Threshold | Margin | Precision (lower bound) | Recall | Coverage | Brier | ECE |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| continuity | noul | 26 | 0.61 | 0.16 | 1.0000 (0.8554) | 0.9412 | 0.8462 | 0.0592 | 0.1500 |
| generationNeed | noul | 19 | 0.5 | 0 | 1.0000 (0.8554) | 1.0000 | 1.0000 | 0.0193 | 0.1295 |
| intent | choice | 16 | — | — | accuracy 0.8125 | — | — | — | — |
| outputCategory | choice | 12 | — | — | accuracy 0.8333 | — | — | — | — |
| retrievalNeed | noul | 19 | 0.5 | 0 | 1.0000 (0.8554) | 1.0000 | 1.0000 | 0.0265 | 0.1537 |
| riskEscalation | noul | 10 | unresolved | — | 0.7500 (0.3562) | 1.0000 | 1.0000 | 0.0365 | 0.1430 |
| searchNeed | noul | 10 | unresolved | — | 1.0000 (0.6892) | 1.0000 | 1.0000 | 0.0205 | 0.1350 |
| toolNeed | noul | 21 | 0.5 | 0 | 1.0000 (0.8554) | 1.0000 | 1.0000 | 0.0214 | 0.1333 |

## Unresolved questions (no threshold enabled)

Metrics for unresolved questions are shown at the grid minimum for reference only; no threshold is enabled.

- **riskEscalation**: no threshold in [0.5,0.95] reaches precision lower bound 0.85 with at least 5 affirmed cases
- **searchNeed**: no threshold in [0.5,0.95] reaches precision lower bound 0.85 with at least 5 affirmed cases

## Latency by language (ms)

| Language | Cases | p50 | p95 | p99 | Below min slice |
| --- | --- | --- | --- | --- | --- |
| de | 31 | 64 | 85 | 105 | no |
| en | 45 | 58 | 88 | 102 | no |
| es | 27 | 68 | 96 | 99 | no |
| zh | 30 | 66 | 90 | 90 | no |

Overall latency: p50 63ms, p95 90ms, p99 102ms over 133 cases.
