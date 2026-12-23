# Making Heimdall choose better: experiment log

Started 2026-12-22. Every attempt is listed, including the ones that failed.

## Goal

Choose a model for each request so that Heimdall costs as little as possible for each correct answer, without being right less often than the best single model.

## Rules, written before the first attempt

1. **Practice and final questions are separate.** Everything is learned and tuned on practice questions. The 2,562 final questions are used once, for the finished router.
2. **The final questions are not completely fresh.** Step 5 and step 6 scored simple baselines on them. No setting was tuned on them, but this is worth knowing.
3. **One number ranks attempts:** cost per correct answer as a share of the best single model's, among attempts that are right at least as often as that model on practice questions.
4. **Two situations are reported.** _Known work:_ new questions on subjects Heimdall has evidence for. _Hidden work:_ subjects left out of the learning completely.
5. **The same models throughout.** The five models from step 5 stay fixed at first. Changing them is an attempt of its own.
6. **Nothing is paid for.** An attempt that would need a paid service says so.
7. **The task's name is never used.** A real request does not say which test it came from.

## Data

Public EmbedLLM results (Apache-2.0): 112 older open models, with assumed prices. It can show which method works, not which of Heimdall's own five models to use.

## Log

- **2026-12-22, stopped before the first attempt.** The plan was to train our own predictor on 29,673 more public questions. The founder asked why we would not use a ready-made decision model first. That is the agreed order, it costs less effort, and a predictor trained on these old models could not be used for Heimdall's own five. No attempt was run, so there is no result. This can restart once Heimdall has logged its own outcomes.
