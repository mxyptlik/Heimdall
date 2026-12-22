# Review reproduction confirmation (FE002 remainder)

Date: 2026-09-26. Source revision: current working tree on `master`. This note
closes the "re-run the reproduction script and attach fresh traces" half of
outstanding item 1 in the [register](../frontend/outstanding-work-register.md).
The "re-status F01–F22 individually" half is **partially** done below and is
explicitly marked where it is not.

## What was run

```bash
pnpm typecheck                      # so the probes import current compiled modules
node docs/reviews/reproduce-review.mjs > docs/reviews/review-traces-2026-09-26.json
```

The script exited 0, which means **the probes executed**, not that the
implementation passed correctness assertions. The original review says the same
thing, and this note does not overstate the result.

Fresh traces: [review-traces-2026-09-26.json](review-traces-2026-09-26.json)
(compare with the original [review-traces.json](review-traces.json)).

## How to read this

Each row below pairs a probe with the finding it exercises and states what the
fresh observation shows. "Consistent with the recorded repair" means the observed
behaviour is what the repaired code should produce **and** the repair is recorded
in `brain.md`; it is not an independent proof of correctness. A row marked
"needs a closer read" is deliberately not claimed.

| Probe            | Finding | Fresh observation                                                                  | Reading                                                                                                                                                     |
| ---------------- | ------- | ---------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| R01              | F02/F05 | `interrupted`; the call carries `maxOutputTokens: 4100`                            | Consistent with the repair: the output bound is sent, and a post-commit interruption does not retry                                                         |
| R02 / R02-signal | F03     | deadline 10 ms, elapsed 93 ms, `interrupted`; provider signal not aborted          | Consistent with the repair: the coordinator bounds the work it awaits                                                                                       |
| R03              | F04     | returns a typed result rather than throwing                                        | Consistent with the repair                                                                                                                                  |
| R04              | F03     | `callsDespitePreAbort: []`                                                         | Consistent with the repair: a pre-aborted request makes no call                                                                                             |
| R05              | F01     | eligibility verdict and ranking for the synthetic candidate                        | Needs a closer read: one candidate is not a floor-enforcement proof                                                                                         |
| R06              | F08     | `retainedCandidate === selected`                                                   | Consistent with the repair: continuity retention is honoured                                                                                                |
| R07              | F11     | `maxP99Ms` and `maxTimeToFirstTokenMs` both present                                | Consistent with the repair                                                                                                                                  |
| R08 / partial    | F12/F13 | bundle selected; partial case omits with reasons `below_threshold`, `token_budget` | Consistent with the repair: omissions carry a reason                                                                                                        |
| R09              | F13     | `ESSENTIAL_TOOLS_DO_NOT_FIT`                                                       | Consistent with the repair: essential tools are refused, not silently dropped                                                                               |
| R10              | F18     | empty cache with bounded counters                                                  | Needs a closer read: an empty cache does not prove the bound is enforced                                                                                    |
| R11–R12          | F09/F10 | `judgeCallsWithEmptyEndpointMetadata: 0`; `uncertain: true`                        | Consistent with the repair: empty endpoint metadata does not bypass egress                                                                                  |
| R13              | F20/F21 | `POLICY_DENIED: quarantined by conflicts: prices.input: USD 12.50 vs USD 999`      | Correct behaviour: a conflicting price is quarantined                                                                                                       |
| R14              | F04/F16 | `failed`                                                                           | Consistent with a typed failure rather than a throw                                                                                                         |
| R15              | F15     | `completed` with a cheap fallback call                                             | Consistent with the repair: an over-budget primary does not block an affordable fallback                                                                    |
| R16              | F17     | `selectedWithoutExchangeRate: cand_review0001`                                     | **Needs a closer read.** This is the currency-comparison probe; the observation should be interpreted against F17's expected state before any claim is made |
| R17              | F19     | two calls across disabled→enabled; `enabledRequestFromCache: false`                | Consistent with the repair: a disabled run does not populate the enabled cache                                                                              |

## Findings not exercised by a probe

F06, F07, F14, F22, F23, F24 and F25 are database, boundary or process findings
that the keyless probes do not reach. Their state is recorded elsewhere:

- **F06** — repaired 2026-09-26 under R-13 (atomic cap-aware reservation, proven
  under concurrency in `budget-admission.test.ts`).
- **F23** — previously recorded FIXED (indexed key lookup with constant-time
  compare).
- **F24** — previously recorded ADDRESSED (scoped claims, lease liveness,
  transition table).
- **F22** — the boundary checker now scans 207 files and is run in CI; the
  original blind spot was relative deep imports.
- **F07, F14, F25** — not re-verified in this pass.

## What this does and does not establish

- **Establishes:** the reproduction script runs against the current checkout and
  its fresh traces are attached; the observations are consistent with the repairs
  recorded since the review.
- **Does not establish:** that every finding is fixed. A keyless probe cannot prove
  absence of a defect, several findings have no probe, and two rows above are
  explicitly unresolved.

**Recommendation:** the remaining rows marked "needs a closer read" (R05, R10, R16)
and the unprobed findings F07/F14/F25 should be closed by a focused pass that reads
each finding's expected state, not by treating these traces as a pass.
