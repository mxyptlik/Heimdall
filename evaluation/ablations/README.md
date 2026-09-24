# Tool-selection ablation fixtures (T043)

Committed inputs and generated outputs for the tool-selection ablation. The
selection mechanics (recall, schema tokens, omissions, repair passes) come
from the **real** gateway code; the outcome labels are **fixture
observations** that demonstrate the gates. Live runs replace them with
recorded outcomes before any setting is enabled in production.

## Contents

| File                                  | Role                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `tool-selection.v1.json`              | Ablation dataset: five tasks with realistic catalogs, essential-tool sets, relevance judgments, one oversized-schema repair case (planner estimate undershoot), adversarial tool descriptions, and a 240-tool catalog. Five configs: `full-catalog` baseline, `deterministic-filter`, `semantic-filter`, `two-pass`, `tight-budget`. The `selectionOverheadBudgetMs` target is a _provisional orchestration guard_ (150 ms), recalibrated from the T049 full-suite runs: on a saturated 2-core host a full pass measures ~50 ms p95, so a 50 ms guard asserted developer-machine speed rather than a regression bound; end-to-end latency is owned by the T046 benchmark suite. |
| `tool-selection.observations.v1.json` | Selection observations produced by the real code (`apps/gateway/test/tool-ablation.test.ts`): visible tool ids, schema tokens, repair passes, errors, omission reasons. Byte-pinned by that test.                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `ablation-config.json`                | Analysis configuration (paths, determinism).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `tool-selection-report.json` / `.md`  | Generated report: aggregates, verdicts, feature decisions, settings proposal, per-task detail.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |

## Regenerate

```sh
# 1. Observations come from the gateway harness test (byte-pinned there).
pnpm --filter @heimdall/gateway exec vitest run test/tool-ablation.test.ts

# 2. Report (byte-pinned by packages/eval-runner/test/ablation.test.ts).
node packages/eval-runner/dist/cli.js ablate --config evaluation/ablations/ablation-config.json
```

## Gate rules the report applies

1. **Essential recall is a hard gate.** A config that loses an essential tool
   is rejected regardless of token savings (`tight-budget` demonstrates this:
   cheapest fixture spend, rejected at 0/4 recall on the large catalog).
2. **Observed outcomes gate second.** A config whose recorded runs failed
   tasks is rejected even when it is the cheapest (`deterministic-filter`:
   95% token savings, rejected at 40% completion).
3. **Savings bar.** A qualifying subset must save at least the configured
   ratio versus the full catalog, or the baseline stays preferred.
4. **Recommendation** ranks qualifying configs by cost per completed task,
   then schema tokens, then recovery requests, then repair passes.

## Recorded findings

- `semantic-filter` is the fixture recommendation: full essential recall,
  full completion, 85% schema-token savings, cost per completed task 0.12
  (fixture).
- The two-pass repair preserves essentials when a planner estimate
  undershoots, at the cost of dropping non-essential relevant tools
  (`heavy_analyzer` omitted as `compatibility_repair`); it qualifies as a
  fallback rather than the default.
- The deterministic shortlist bound (200) can drop a highly relevant
  late-sorting tool (`zzz_special_search` omitted as `shortlist_bound`);
  relevance does not reorder the shortlist. Recorded as a settings finding
  for live tuning.
- Excluded product features (complexity, goal, hedging, planning) are
  rejected by validation and never compared.

## Live ablation (gated)

Live ablation replaces the fixture outcomes with recorded runs from the
evaluation runner (replay first, then budgeted live runs) and reruns this
pipeline. Thresholds and shortlist limits then come from task outcomes
rather than fixture labels.
