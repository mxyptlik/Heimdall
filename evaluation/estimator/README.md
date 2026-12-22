# Task-cost estimator fixtures (T044)

Committed inputs and generated artifacts for the calibrated task-cost
estimator. Fitting runs on the fit split only and evaluation on the holdout
split only; both refusals are enforced in code, so target leakage fails
loudly. Numbers here are **fixture-provisional**: they demonstrate the
machinery, gates, and fallback rules, not measured provider billing.

## Contents

| File                                | Role                                                                                                                                                                                                                                                                                              |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `task-traces.v1.json`               | 31 synthetic task traces (24 fit / 7 holdout) across `bug-fix`, `test-writing`, `documentation` (thin, family-pooled), and `refactor` (unsupported, baseline-only). Includes failed attempts, retries, classifier overhead, a caller-reported verification cost, and a measured switch-loss case. |
| `estimator-config.json`             | Fitting parameters and determinism (`fixedNow`).                                                                                                                                                                                                                                                  |
| `task-cost-estimator.json`          | Generated artifact: per family × candidate expected cost, admission upper bound, cost per success, success-rate lower bound, measured switch loss, classifier overhead, and fallback rules.                                                                                                       |
| `task-cost-evaluation.json` / `.md` | Generated holdout evaluation against the conservative admission-bound estimator: MAE, improvement ratio, under-prediction rate, success Brier, and verdicts.                                                                                                                                      |

## Regenerate

```sh
node packages/eval-runner/dist/cli.js estimate --config evaluation/estimator/estimator-config.json
```

Byte-identical output is pinned by `packages/eval-runner/test/task-estimator.test.ts`.

## Rules the pipeline enforces

- **No leakage.** `fitEstimator` refuses holdout rows and `evaluateEstimator`
  refuses fit rows, both listing the offending task ids.
- **Separated quantities.** Expected remaining cost, admission upper bound,
  and the observed bill are distinct fields; the fitted mean is never used as
  a bound.
- **Exact units.** Money is nanos arithmetic; a task total counts every
  attempt once plus verification and classifier overhead once; unknown attempt
  spend is excluded from means and counted, never treated as zero.
- **Sparse data falls back.** Candidates below `minGroupSamples` are pooled at
  the family level with a family-wide conservative bound; families below
  `minFamilySamples` and candidates that lose their holdout evaluation stay
  baseline-only (the T011 conservative estimator), with reasons recorded.
- **Switch loss is measured or absent.** A switch-loss value requires at least
  two switched observations and a positive difference; otherwise callers add
  the T011 estimated switching cost instead.

## Live fitting (gated)

Live fitting uses traces converted from evaluation reports
(`observationsFromReport`) once budgeted live runs exist; until then the
artifact keeps `fixture-provisional` status and no production routing consumes
it.
