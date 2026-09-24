# Estimator evaluation task-cost-fixture-2026-09-24

- Generated at 2026-09-24T00:00:00.000Z; dataset sha256 88190b110fcb8831….
- 3 fitted group(s) beat the conservative estimator; 2 must stay baseline-only and 0 lack holdout cost evidence.

| Family | Candidate | Holdout | Cost samples | MAE fitted | MAE conservative | Improvement | Under-predictions | Brier | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| bug-fix | cand_eval00000001 | 2 | 2 | 0.03 USD | 0.05 USD | 0.4000 | 0 (0.0000) | 0.0400 | beats-baseline |
| bug-fix | cand_eval00000002 | 1 | 1 | 0.003 USD | 0.005 USD | 0.4000 | 0 (0.0000) | 0.0400 | beats-baseline |
| documentation | cand_eval00000001 | 1 | 1 | 0.007 USD | 0.007 USD | 0.0000 | 0 (0.0000) | 0.0000 | does-not-beat |
| test-writing | cand_eval00000001 | 1 | 1 | 0.005 USD | 0.035 USD | 0.8571 | 0 (0.0000) | 0.0625 | beats-baseline |
| test-writing | cand_eval00000002 | 1 | 1 | 0.1175 USD | 0.11 USD | -0.0682 | 1 (1.0000) | 0.0000 | does-not-beat |

Holdout rows with no fitted group (baseline-only): ref-a-h1.

