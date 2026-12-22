# Pre-registered launch evaluation (T045)

This document pre-registers the held-out evaluation that will recalibrate the
launch gates. It is written **before** the run exists and is not edited after
inspecting results; changes require a new dated pre-registration.

## Purpose

Decide whether Heimdall's routing can carry a production quality claim per
profile: bounded non-inferiority against the profile's production baseline,
material cost reduction per successful task, acceptable tail latency, and
bounded reliability, tool-recall, and no-route behavior. Failure or
insufficient power blocks production claims only; development continues.

## Run definition (to be executed under budgeted live credentials)

- **Data**: the sealed held-out task split from the evaluation manifest
  (`evaluation/` split machinery; the test split stays sealed until a recorded
  `--allow-test <reason>` authorization). Tasks are paired: the same task runs
  against the baseline and the candidate with identical budgets, tools, and
  retry policy.
- **Baseline**: `strongest-eligible` — always-strongest eligible candidate
  under the same policy. Static-rule and cheapest-eligible comparisons are
  recorded alongside in the run report; only `strongest-eligible` feeds the
  quality gate.
- **Candidate**: the router with the settings under test (feature flags and
  thresholds recorded in the run report; currently `semantic-filter`, see the
  ablation report).
- **Metrics**: task success (paired), cost per successful task (both arms),
  router p95 excluding provider time, attempt success rate, essential-tool
  recall over tool-bearing tasks, no-route rate, and total spend.
- **Interval method**: paired Wald difference on discordant pairs
  (`paired-wald-difference`), one-sided confidence from the gate file.
- **Power**: required paired count per profile is computed from the gate's
  margin, discordance assumption, and power
  (`sampleSizeForPairedDifference`); the gate file's `minPairedTasks` must
  equal that computation (checked by test). If the observed discordance
  differs materially, recalibrate `discordanceAssumption` and `minPairedTasks`
  from the completed run and re-run — never lower the requirement after seeing
  the result.

## Stopping rule

The run stops early only when (a) spend reaches `stoppingRule.maxSpendUsd`, or
(b) the quality lower bound is already below `-margin` at the required paired
count. There is no stopping for promising interim results and no peeking
adjustments; the analysis is the mechanical gate evaluation.

## Gate values

Committed in `launch-gates.v1.json` with a recorded derivation per gate and
`status: provisional-fixture`. The values are grounded in the evidence
available before any live run: replay cost ratios (46% cheaper), ablation
schema savings (85%) and essential-recall invariants, the standing policy
reliability floor (0.99), and the classifier working budget (5000 ms) against
measured selection overhead (<50 ms). Every value is set; none is a default.

## After the run

1. Assemble the measurement (`gate-measurement.v1`) from the run report;
   `pnpm --filter @heimdall/eval-runner` `gates --config …` produces the
   pass/fail report mechanically.
2. If any gate fails or is underpowered, production claims stay blocked;
   fix the cause and re-run under this pre-registration or a new one.
3. Only a fully passing run with adequate power flips the gate file to
   `live-calibrated` (a separate, reviewed change).
