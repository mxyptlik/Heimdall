# @heimdall/eval-runner

Reproducible offline evaluation runner (T041) and classifier calibration
pipeline (T042). Runs fixed tasks against candidate configurations,
isolates workspaces, freezes dataset versions, and collects every attempt,
spend figure, latency, and caller success check into a canonical report.
Keyless replay is byte-identical; paid execution is explicit and isolated to
live mode.

## Run it

```sh
# Keyless replay of the committed smoke fixtures (no credentials, no network):
pnpm --filter @heimdall/eval-runner typecheck
node packages/eval-runner/dist/cli.js run --config evaluation/runs/replay-smoke-config.json

# Classifier calibration from committed fixture observations:
node packages/eval-runner/dist/cli.js calibrate --config evaluation/calibration/calibration-config.json

# Tool-selection ablation from committed observations:
node packages/eval-runner/dist/cli.js ablate --config evaluation/ablations/ablation-config.json

# Task-cost estimator fit + holdout evaluation from committed traces:
node packages/eval-runner/dist/cli.js estimate --config evaluation/estimator/estimator-config.json

# Launch gates against committed demonstration measurements:
node packages/eval-runner/dist/cli.js gates --config evaluation/gates/gates-config.json
node packages/eval-runner/dist/cli.js gates --config evaluation/gates/gates-config-underpowered.json
node packages/eval-runner/dist/cli.js gates --config evaluation/gates/gates-config-failing.json

# Paid live run against a real gateway (explicit twice, credentials by name):
HEIMDALL_BASE_URL=https://heimdall.example.com HEIMDALL_API_KEY=... \
  node packages/eval-runner/dist/cli.js run --config runs/live.json --live
```

Exit 0 means the run completed and the report was written; task failures
are data, not run failures. Exit 1 means config, budget, credential, or
infrastructure failure.

## Run configuration

One JSON file: `runId` (stable, required for replay determinism), `mode`
(`replay` or `live`), `policyRef`, `tasksFile` (task-schema records),
`scriptsFile` (replay only), `judgeVerdictsFile` (optional),
`splitsFile` (optional, defaults to no seal information),
`candidateConfigs` (named strategies pinning one candidate each, with a
recorded rationale), `budgets`, and `fixedNow` (required in replay mode:
every clock read uses it, so reports are byte-identical).

## Modes

- **Replay** (default, CI): the stub gateway serves scripted routes, catalog,
  and per-attempt SSE from `scriptsFile` through the real SDK client. No
  gateway, no providers, no spend. Missing scripts fail loudly; nothing is
  invented.
- **Live**: the same code path against a real gateway. Requires `--live`
  plus `HEIMDALL_BASE_URL`/`HEIMDALL_API_KEY` in the environment; only the
  names reach the report, values are never logged. Spend ceilings stop
  scheduling (remaining tasks are `abandoned`, spend retained).

## Candidate configurations

Each config pins one candidate with a documented strategy
(`strongest`, `cheapest-eligible`, `static-rule`, `baseline`) and a
rationale recorded verbatim. The report compares them on identical tasks:
success counts, spend including failed and abandoned attempts, cost per
successful task, and median latency.

## Success checks

- **Executable** tasks materialize a fresh temp workspace (`TASK.md`, harness
  files, `model-output.txt`) and run the check command with cwd isolation, a
  scrubbed environment (no `*KEY*`/`*TOKEN*`/`*SECRET*`/`*PASSWORD*`), no
  shell, and a kill timeout. Exit code maps to `tests_passed`/`tests_failed`
  (or `completed`/`failed`). Networked tasks never execute checks.
- **Rubric** tasks need a judge verdict (`pass`/`fail` with judge identity
  and version) or they stay `missing` — missing outcomes are never successes.

## Splits and leakage

The sealed test split never runs without `--allow-test <reason>`, and the
reason is recorded in the report. Train/tune/example run by default. The
report states which splits ran and whether the test split ran.

## Spend accounting

Exact nanos math on usage × catalog prices. Attempts without usage or
prices report unknown spend, never zero. Totals are per currency; failed and
abandoned spend stays visible in every aggregate.

## Reports

`report.json` (canonical sorted-keys bytes) and `report.md` (human table)
land in `outDir`, next to per-attempt `workspaces/`. The report records
dataset hashes, dependency versions, candidate revisions and aliases (with
explicit unknown flags when the transport does not report them), judge
configuration, budgets, credential names, and the leakage statement.

## Classifier calibration (`calibrate`)

Turns held-out classifier observations into confusion/calibration metrics,
latency distributions, and versioned decision thresholds bound to one exact
engine/model/projector/rubric revision set. Honesty rules are enforced in
code: a threshold is enabled only when the Wilson lower bound of its
precision meets the target over a minimum number of affirmed cases and the
abstention stays within bounds; the uncertainty margin comes only from
observed under-performance of the band zone; anything else is reported
unresolved with a reason — never an invented number. Fixture observations
produce a `fixture-provisional` artifact; only recorded live observations
produce a `live-calibrated` one. Rubric/model/projector changes make an
artifact stale (`validateThresholdsArtifact`), and the feature cache keys
bind the artifact version so recalibration invalidates cached mapped
bundles rather than silently reinterpreting them. See
[`evaluation/calibration/README.md`](../../evaluation/calibration/README.md).

## Tool-selection ablation (`ablate`)

Combines the committed ablation dataset with selection observations produced
by the real gateway selection code and applies the T043 gates: essential
recall first (a config that loses an essential tool is rejected regardless
of token savings), observed outcomes second (a config whose runs failed
tasks is rejected even when cheapest), then the savings bar; qualifying
configs are ranked by cost per completed task. The report records verdicts,
feature decisions with reasons, the settings proposal, and per-task detail.
Fixture outcomes are labeled; excluded product features (complexity, goal,
hedging, planning) are rejected by validation. See
[`evaluation/ablations/README.md`](../../evaluation/ablations/README.md).

## Task-cost estimator (`estimate`)

Fits transparent task-conditioned cost/success estimates from whole-task
traces (fit split only), evaluates them on a held-out split against the
conservative admission-bound estimator, and records fallback rules. Leakage
is refused loudly in both directions; expected remaining cost, admission
upper bound, and the observed bill stay separate fields; money is exact nanos
arithmetic with each attempt, verification cost, and classifier overhead
counted once. Thin candidates pool at the family level with a conservative
family-wide bound; unsupported families and groups that lose their holdout
evaluation stay baseline-only. Measured switch loss requires enough switched
observations, otherwise callers use the T011 estimated switching cost. See
[`evaluation/estimator/README.md`](../../evaluation/estimator/README.md).

## Launch gates (`gates`)

Evaluates one measurement against the checked-in per-profile gate file: paired
non-inferiority on task success (one-sided confidence), cost per successful
task against the baseline, router p95 excluding provider time, attempt
success, essential-tool recall, and no-route rate, plus the pre-registered
stopping rule. Validation rejects any unset required value; `minPairedTasks`
must match the recorded power inputs; a failed or underpowered run reports
that production claims are blocked while development continues. See
[`evaluation/gates/README.md`](../../evaluation/gates/README.md).
