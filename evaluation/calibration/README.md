# Classifier calibration fixtures (T042)

Fixture inputs and generated artifacts for the classifier calibration
pipeline. Everything here is **fixture-provisional**: the pipeline, rules,
and binding checks are real; the numbers are plumbing evidence and must never
be represented as live classifier accuracy.

## Contents

| File                                                | Role                                                                                                                                                                                     |
| --------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `classifier-cases.v1.json`                          | Synthetic observations: 133 labeled judgments across 8 questions and four language slices (en/de/zh/es), with deliberate confident clusters, boundary noise, and sample-size shortfalls. |
| `calibration-config.json`                           | Targets and determinism (`fixedNow`): min precision 0.85, max abstention 0.35, 90% confidence, min 5 affirmed / 4 band cases.                                                            |
| `thresholds.json`                                   | Generated thresholds artifact: per-question thresholds/margins for resolved questions, unresolved list, and the exact engine/model/projector/rubric binding.                             |
| `calibration-report.json` / `calibration-report.md` | Generated metrics: confusion, precision with Wilson lower bound, recall, coverage, Brier, ECE per question; pooled language slices; latency percentiles.                                 |

## Regenerate

```sh
node packages/eval-runner/dist/cli.js calibrate --config evaluation/calibration/calibration-config.json
```

Byte-identical output is pinned by `packages/eval-runner/test/calibration.test.ts`;
changing the dataset or the rules fails that test until the artifact is
regenerated. The engine/model/projector/rubric binding is pinned separately
by `apps/gateway/test/calibration-binding.test.ts`: bumping any rubric
version fails until recalibrated.

## What the fixture demonstrates

- Resolved questions (`continuity` 0.61 ± 0.16 band, `toolNeed`,
  `retrievalNeed`, `generationNeed` at 0.50) and unresolved questions
  (`riskEscalation`, `searchNeed`) — an under-powered question gets no
  invented threshold.
- The uncertainty band: `continuity`'s boundary cases (0.45–0.60, mostly
  mislabeled) are excluded from the decided zone.
- Language slices: pooled precision/recall per language at each question's
  proposed threshold, with a below-min-slice flag for thin slices.
- Latency distributions: per-language nearest-rank p50/p95/p99 from
  observation latencies.

## Live calibration (gated)

Live calibration replaces `observationKind: "fixture"` with
`"recorded-live"` and Jev-reported model/usage/latency from held-out
traffic. It needs paid credentials and spend authorization; until that
runs, artifacts keep the `fixture-provisional` status and the service keeps
its `provisional-v1` thresholds. Production enablement of a calibrated
artifact is operator wiring (T049) and must first pass the binding check.
