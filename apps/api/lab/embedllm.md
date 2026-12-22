# Replay of recorded results: EmbedLLM

Written by `python -m lab replay`. Do not edit.

**Routing wins: it is cheaper for each success and not measurably worse.**

Models and rules were chosen on 2,602 questions and scored on 2,562 others, in 70 kinds of task. Ranges are 95% intervals.

| Way of choosing          | Success, %          | Against best model, points | Cost per million successes, $ | Cost against best model, % |
| ------------------------ | ------------------- | -------------------------- | ----------------------------- | -------------------------- |
| Heimdall router          | 65.6 (63.8 to 67.4) | +2.2 (+0.5 to +3.9)        | 142.44 (137.55 to 147.50)     | 43 (41 to 44)              |
| Best single model        | 63.4 (61.5 to 65.3) | -                          | 334.88 (324.38 to 345.72)     | -                          |
| Cheapest model           | 28.5 (26.8 to 30.3) | -34.9 (-37.3 to -32.5)     | 5.32 (5.00 to 5.67)           | 2 (1 to 2)                 |
| Task table               | 65.6 (63.8 to 67.4) | +2.2 (+0.5 to +3.9)        | 142.44 (137.55 to 147.50)     | 43 (41 to 44)              |
| Router choices, shuffled | 55.0 (53.1 to 56.9) | -8.4 (-9.6 to -7.3)        | 176.15 (171.38 to 181.06)     | 53 (52 to 54)              |
| Perfect choice           | 83.3 (81.8 to 84.7) | +19.9 (+18.3 to +21.4)     | 34.64 (32.54 to 36.88)        | 10 (10 to 11)              |

- **Shuffled** uses the same models as often as the router, on random questions. A router that is no better than this has learned nothing about the questions.
- **Perfect choice** knows the answers beforehand, so it shows the most to gain.
- Routing wins only if its cost range is below 100% and its success range is no lower than -2 points.

## Models

| Model                                  | Billions of parameters | Used by the router, % |
| -------------------------------------- | ---------------------- | --------------------- |
| `Qwen/Qwen1.5-0.5B-Chat`               | 0.5                    | 13.2                  |
| `meta-llama/Meta-Llama-3-8B-Instruct`  | 8                      | 6.1                   |
| `upstage/SOLAR-10.7B-Instruct-v1.0`    | 10.7                   | 21.0                  |
| `CausalLM/34b-beta`                    | 34                     | 35.0                  |
| `meta-llama/Meta-Llama-3-70B-Instruct` | 70                     | 24.6                  |

## What this does not show

- **These are old, small, open models.** The result tests the method, not the models Heimdall uses.
- **Prices are assumed.** The dataset has none, so a model costs $0.01 per million tokens for each billion parameters, with 200 output tokens for each answer.
- **The kind of task is given.** A real request does not say which test it came from.
- **Mostly short questions with one right answer.** Not coding, tools or long chats.
- Retries, routing calls and lost cache are not in these costs.

Source: [EmbedLLM](https://huggingface.co/datasets/RZ412/EmbedLLM), Apache-2.0. Only results are stored here, not questions.
