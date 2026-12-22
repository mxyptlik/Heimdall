# G7 batching review — resolved 2026-09-24

Status: **resolved for V1** (batch A stays batched; dependent stages are
never run concurrently with their inputs). Evidence below; revisit triggers
at the end. Owner: implementation engineer (T042).

## The starred decision

`docs/decision-answers.md` G7: "Batch independent judgments over the same
available state; use another stage only when earlier results create
necessary input, evidence, or options." The founder asterisked it: "revisit
the actual dependency graph and measured latency/cost before
implementation." This review supplies that graph and those measurements.

## Dependency graph (registry truth)

Source of truth: `RUBRICS` in `apps/gateway/src/modules/understanding/domain/semantic.ts`,
validated by `validateRegistry` and pinned by `apps/gateway/test/g7-batching.test.ts`.

| Question       | Batch | Inputs                            | Requires                 | Consumer                                                |
| -------------- | ----- | --------------------------------- | ------------------------ | ------------------------------------------------------- |
| continuity     | A     | routingState, messages            | request                  | T013 continuity reducer                                 |
| intent         | A     | messages                          | request                  | T015/T027 ranking evidence                              |
| riskEscalation | A     | messages, declaredImportance      | request                  | T004 floor enforcement                                  |
| toolNeed       | A     | messages, toolSelection.enabled   | request                  | T014 shortlist gating                                   |
| searchNeed     | A     | messages                          | request                  | T014 shortlist gating                                   |
| retrievalNeed  | A     | messages                          | request                  | T014 shortlist gating                                   |
| generationNeed | A     | messages                          | request                  | T014 shortlist gating                                   |
| outputCategory | A     | messages, outputSchema            | request                  | T015 ranking context                                    |
| toolRelevance  | B     | toolId, toolDescription, messages | catalog, batchA.toolNeed | T014 relevance interpretation (parameterized by toolId) |

Facts the graph establishes:

- Every batch-A question reads only the shared projected state or request
  fields. None consumes another batch-A answer (`validateRegistry` rejects
  `batchA.*` dependencies in batch A).
- `toolRelevance` is the only dependent question: it needs the code-built
  shortlist (`catalog`) and one batch-A answer (`toolNeed`), and is
  parameterized per tool.

## Equivalence condition (when batching is allowed)

Questions may share one classifier call only when their inputs are the same
object. `understand` projects state exactly once
(`projectState(request, priorState)`), then asks all batch-A questions
against that one projection; the context line in every instruction is the
same objective string. The test suite `g7-batching.test.ts` proves the
service asks exactly the batch-A set, in exactly one judge call, with a
single shared state (`calls` has length 1; `questionsAsked` equals the
batch-A names).

## Cost evidence (exact, measured)

Measured in `apps/gateway/test/g7-batching.test.ts` with the deterministic
token estimator (ceil of chars/4) over the standing "fix the login bug"
slice:

- Batch A = 8 questions; batched accounting: state 6 + Σ questions 212 =
  **218 tokens in 1 classifier request** (per-question estimates
  [31, 30, 25, 19, 27, 27, 24, 29]).
- Sequential counterfactual (same estimator, same questions): 6 × 8 + 212
  = **260 tokens across 8 requests**; the state is re-sent per question.
- Batched saves 42 estimated tokens (≈16%) and 7 round trips on this slice;
  the gap grows linearly with state size for the same questions.
- The test asserts the arithmetic exactly (`sequential − batched =
stateTokens × (questions − 1)`) and checks the classifier budget
  (`fitsClassifierBudget`) on both forms.

Latency: batching replaces N sequential round trips with one for the
independent set. Fixture latency distributions (p50/p95/p99 per language
slice) live in the T042 calibration report; they are pipeline plumbing
evidence only — **no vendor performance claims are imported**, and the
production latency comparison (classifier time slice vs provider time)
belongs to the T046 load benchmarks.

## Dependent stages are separated, never concurrent

- The understanding stage asks batch A only; `toolRelevance` is not asked
  there and its inputs do not exist yet (the shortlist is built later in
  tool selection, T014/T038). `g7-batching.test.ts` asserts the batch-B
  name never appears, with tool selection enabled and a catalog present.
- Because batch B is deferred to a later stage, V1 contains no code path
  that could run batch B concurrently with batch A. When batch B is wired,
  its inputs are already materialized (shortlist + `toolNeed`), so the
  correct and only implementation is sequential: shortlist first, then the
  dependent questions.
- The understanding service remains bounded at one semantic stage
  (`stagesUsed ≤ 1`, `jevCalls ≤ 1`), pinned by the same tests.

## Resolution and invariants

1. Batch A is batched (one call per request); this is
   equivalence-preserving by the graph above.
2. Batch B is a separate, later, sequential stage; nothing dependent runs
   concurrently with its inputs.
3. The batching decision is re-validated automatically when rubrics change:
   the registry validator and the G7 tests run on every build, and the
   T042 calibration binding test fails on any rubric version change.

## Revisit triggers (the star)

Re-open this review if any of the following happens:

- A rubric gains a within-batch dependency (the validator would reject it —
  design a new stage deliberately, with its own evidence).
- T046 measures classifier latency/cost where sequential parses or
  truncated distributions beat one batched call for the same questions.
- The classifier engine changes (new model/version) such that batching
  behavior differs; rerun the T042 calibration and this review against
  recorded observations.

No revisit trigger is active as of 2026-09-24.
