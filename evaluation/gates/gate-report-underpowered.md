# Launch-gate report fixture-underpowered-2026-09-24

- Profile: coding-agent; baseline: strongest-eligible; gate file status: **provisional-fixture**.
- Overall: **insufficient-power** — Production claims are blocked: insufficient power on quality, reliability, toolRecall, noRoute. Development continues; rerun the pre-registered evaluation with the required sample.
- Stopping rule: no stop condition met.

| Gate | Status | Observed | Requirement | Method |
| --- | --- | --- | --- | --- |
| quality | insufficient-power | lower bound -0.018865 (baseline-only 7, candidate-only 10, n=200) | paired difference lower bound >= -0.03 at 0.95 | paired-wald-difference |
| cost | pass | ratio 0.540541 (0.12 / 0.222 USD) | cost per successful task <= 0.70 x baseline | exact decimal ratio |
| latency | pass | 180 ms | router p95 <= 500 ms excluding provider time | measured percentile |
| reliability | insufficient-power | 90/90 attempts | attempt success rate lower bound >= 0.99 at 0.95 | wilson-lower-bound |
| toolRecall | insufficient-power | 12/12 across 12 tasks | essential tool recall >= 0.95 over >= 30 tasks | measured ratio |
| noRoute | insufficient-power | 2/80 tasks | no-route rate <= 0.05 over >= 100 tasks | measured ratio |

- **quality**: paired tasks 200 below the pre-registered requirement 1031
- **cost**: ratio 0.540541 is at or below 0.70
- **latency**: router p95 180 ms is within 500 ms
- **reliability**: attempts 90 below the required 100
- **toolRecall**: tasks 12 below the required 30
- **noRoute**: tasks 80 below the required 100

## Value derivations (provisional until the pre-registered live run)

- Margin 3pp absolute at one-sided 95% bounds tolerable regression without hiding material degradation; required pairs computed as ceil((z0.95 + z0.80)^2 * 0.15 / 0.03^2) = 1031 with the discordance assumption recorded. Recalibrate with the observed discordance after the pre-registered run.
- Material cost-reduction target (>= 30% below baseline). Fixture evidence already below this bar: replay comparison 46% cheaper and ablation schema savings 85%; the target leaves headroom for live conditions.
- Provisional ceiling: the classifier working budget is 5000 ms and measured pure selection overhead stays under 50 ms; T046 measures the real distribution and recalibrates this value.
- Matches the standing policy floor (minSuccessRate 0.99) evaluated as a Wilson lower bound at the profile confidence; minimum sample 100 attempts.
- The ablation invariant requires essential recall 1.0 for a recommendation; the live gate tolerates 5% measurement slack over at least 30 tool-bearing tasks.
- No-route behavior must stay exceptional under the conservative eligibility rules; 5% of at least 100 tasks.
