# Launch gates (T045)

The quality floor and launch-metric specification: a complete gate file, a
mechanical evaluator, three committed demonstration reports, and the
pre-registration for the live held-out run.

## Contents

| File                               | Role                                                                                                                                                                                                                                                                                       |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `launch-gates.v1.json`             | Per-profile gates for `coding-agent`, `chat`, and `rag`: non-inferiority margin, cost cap, router-p95 ceiling, reliability floor, essential-tool-recall floor, no-route cap, and the stopping rule. Every required value is set and carries its derivation. `status: provisional-fixture`. |
| `pre-registration.md`              | The held-out run pre-registered before inspection: data, baselines, metrics, interval method, power requirement, stopping rule, and the recalibration rule.                                                                                                                                |
| `measurement-fixture.v1.json`      | Demonstration measurement where every gate passes.                                                                                                                                                                                                                                         |
| `measurement-underpowered.v1.json` | Demonstration measurement where sample sizes fall below the pre-registered requirements: production claims are blocked as `insufficient-power` while development continues.                                                                                                                |
| `measurement-failing.v1.json`      | Demonstration measurement where every gate fails and the spend cap triggers the stopping rule.                                                                                                                                                                                             |
| `gates-config*.json`               | Configs that bind a gate file to a measurement and a report base name.                                                                                                                                                                                                                     |
| `gate-report*.json` / `.md`        | Generated reports (byte-pinned by `packages/eval-runner/test/gates.test.ts`).                                                                                                                                                                                                              |

## Regenerate

```sh
node packages/eval-runner/dist/cli.js gates --config evaluation/gates/gates-config.json
node packages/eval-runner/dist/cli.js gates --config evaluation/gates/gates-config-underpowered.json
node packages/eval-runner/dist/cli.js gates --config evaluation/gates/gates-config-failing.json
```

## Rules the pipeline enforces

- **No unset required value.** Validation rejects a gate file with a missing
  field; there are no defaults. Every gate carries its derivation text.
- **Mechanical pass/fail.** `evaluateGates` computes each gate from the
  measurement and reports `pass`, `fail`, `insufficient-power`, or
  `insufficient-evidence` with the observed value, requirement, and method.
- **One-sided confidence.** The declared confidence is one-sided and applies
  to the paired-difference interval, the non-inferiority decision, the Wilson
  reliability bound, and the sample-size alpha alike.
- **Power is pre-registered and checked.** `minPairedTasks` must equal
  `sampleSizeForPairedDifference` over the recorded margin, discordance
  assumption, confidence, and power (enforced by test for every profile).
- **Claims, not development, are blocked.** A failed or underpowered run
  reports `productionClaimBlocked: true` with the exact gates and reasons;
  development continues.
- **Baselines are declared and checked.** The measurement's `baselineKind`
  must match the gate's declared baseline (`strongest-eligible`); mismatches
  throw instead of comparing unlike things.

## Provisional status

Gate values are grounded in pre-live evidence (replay cost ratios, ablation
recall invariants, the standing reliability floor, the classifier working
budget) and are marked `provisional-fixture`. Only a fully passing,
adequately powered run under the pre-registration may flip the gate file to
`live-calibrated`.
