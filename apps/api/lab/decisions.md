# Comparison of decision models

Written by `python -m lab compare`. Do not edit.

**Not decided: no decision model has answered every question yet. Even always recognising the kind of work fails this test, so this data cannot tell.**

## Work it has not seen

Each of 56 subjects is hidden in turn, and the rules for it are learned from the others. The models and the best single model stay the same. This decides.

| Described by               | Success, % | Against best model, points | Cost against best model, % | Against shuffled, points | Its fee, % of cost |
| -------------------------- | ---------- | -------------------------- | -------------------------- | ------------------------ | ------------------ |
| Length of the question     | 64.6       | +1.2 (-2.1 to +4.5)        | 66 (55 to 79)              | +2.0 (+0.2 to +3.8)      | 0.0                |
| Nothing: one cheaper model | 62.0       | -1.4 (-8.5 to +5.6)        | 50 (44 to 56)              | +0.0 (-0.1 to +0.1)      | 0.0                |
| Task table                 | 63.4       | +0.0 (-0.1 to +0.1)        | 100 (100 to 100)           | +0.0 (-0.1 to +0.1)      | 0.0                |
| Control: kind always right | 59.1       | -4.3 (-11.5 to +2.9)       | 53 (43 to 65)              | +0.9 (-3.1 to +4.9)      | 0.0                |
| Control: kind at random    | 61.8       | -1.6 (-7.4 to +4.2)        | 65 (60 to 69)              | -0.6 (-1.5 to +0.4)      | 0.0                |

- **To pass**, the cost range must be below 100%, the success range no lower than -2 points, and the range against shuffled above 0.
- **Task table** knows nothing about a hidden subject, so it always uses the best model.
- **Length** is free. A decision model that does no better than this is not worth paying.
- **Nothing** describes no question: it uses the cheapest model that did nearly as well as the best one overall.
- **Controls** are not decision models. They show the best and worst that recognising the kind of work could do here. The kinds were sorted by hand.
- The decision model is picked on 2,602 questions and judged on 2,562 others.
- Ranges are 95% intervals. Each subject counts as one piece of evidence, so they are wider than in the [replay](embedllm.md).

## Work it has seen

Rules are learned from every subject. The task table is told the exact task, which a real request rarely says. Ranges here count each question, as in the replay.

| Described by               | Success, % | Against best model, points | Cost against best model, % | Against shuffled, points | Its fee, % of cost |
| -------------------------- | ---------- | -------------------------- | -------------------------- | ------------------------ | ------------------ |
| Length of the question     | 65.3       | +1.8 (+0.5 to +3.2)        | 66 (64 to 68)              | +2.6 (+1.7 to +3.5)      | 0.0                |
| Nothing: one cheaper model | 62.0       | -1.4 (-3.2 to +0.3)        | 50 (48 to 51)              | +0.0 (-0.1 to +0.1)      | 0.0                |
| Task table                 | 65.6       | +2.2 (+0.5 to +3.9)        | 43 (41 to 44)              | +10.6 (+9.2 to +11.9)    | 0.0                |
| Control: kind always right | 66.8       | +3.4 (+2.1 to +4.7)        | 57 (55 to 59)              | +6.1 (+5.1 to +7.1)      | 0.0                |
| Control: kind at random    | 62.7       | -0.7 (-2.1 to +0.7)        | 66 (65 to 68)              | +0.3 (-0.6 to +1.1)      | 0.0                |

## The decision models

None has answered every question yet.

- `perplexity/pplx-decider-v1.3:free` has answered only 20.

## What this does not show

- The limits of the [replay](embedllm.md) apply here too: old models, assumed prices and short questions.
- Fees are real but the models' prices are assumed, so the fee's share is a rough guide.
- Risk and the need for tools are not tested: these questions have neither.
