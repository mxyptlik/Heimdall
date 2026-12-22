# Launch-gate report fixture-failing-2026-09-24

- Profile: coding-agent; baseline: strongest-eligible; gate file status: **provisional-fixture**.
- Overall: **fail** — Production claims are blocked: failed gates quality, cost, latency, reliability, toolRecall, noRoute.
- Stopping rule: stop (spend 60.00 USD reached the cap 50.00; quality lower bound is already below the tolerated margin at the required sample size).

| Gate | Status | Observed | Requirement | Method |
| --- | --- | --- | --- | --- |
| quality | fail | lower bound -0.052644 (baseline-only 80, candidate-only 40, n=1100) | paired difference lower bound >= -0.03 at 0.95 | paired-wald-difference |
| cost | fail | ratio 0.950000 (0.19 / 0.20 USD) | cost per successful task <= 0.70 x baseline | exact decimal ratio |
| latency | fail | 700 ms | router p95 <= 500 ms excluding provider time | measured percentile |
| reliability | fail | lower bound 0.977243 (985/1000) | attempt success rate lower bound >= 0.99 at 0.95 | wilson-lower-bound |
| toolRecall | fail | recall 0.900000 (36/40 across 40 tasks) | essential tool recall >= 0.95 over >= 30 tasks | measured ratio |
| noRoute | fail | rate 0.080000 (88/1100) | no-route rate <= 0.05 over >= 100 tasks | measured ratio |

- **quality**: lower bound -0.052644 exceeds the tolerated regression -0.03
- **cost**: ratio 0.950000 exceeds 0.70
- **latency**: router p95 700 ms exceeds 500 ms
- **reliability**: lower bound 0.977243 is below 0.99
- **toolRecall**: recall 0.900000 is below 0.95
- **noRoute**: rate 0.080000 exceeds 0.05

## Value derivations (provisional until the pre-registered live run)

- Margin 3pp absolute at one-sided 95% bounds tolerable regression without hiding material degradation; required pairs computed as ceil((z0.95 + z0.80)^2 * 0.15 / 0.03^2) = 1031 with the discordance assumption recorded. Recalibrate with the observed discordance after the pre-registered run.
- Material cost-reduction target (>= 30% below baseline). Fixture evidence already below this bar: replay comparison 46% cheaper and ablation schema savings 85%; the target leaves headroom for live conditions.
- Provisional ceiling: the classifier working budget is 5000 ms and measured pure selection overhead stays under 50 ms; T046 measures the real distribution and recalibrates this value.
- Matches the standing policy floor (minSuccessRate 0.99) evaluated as a Wilson lower bound at the profile confidence; minimum sample 100 attempts.
- The ablation invariant requires essential recall 1.0 for a recommendation; the live gate tolerates 5% measurement slack over at least 30 tool-bearing tasks.
- No-route behavior must stay exceptional under the conservative eligibility rules; 5% of at least 100 tasks.
