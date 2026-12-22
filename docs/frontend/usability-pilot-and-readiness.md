# Client usability pilot and live-readiness record (FE061)

Status: the **pilot script and readiness record are prepared**. The observation
itself requires a human participant and has **not** been run, so this card is not
claimed complete. The record below is the honest pre-pilot state: what is ready,
what is blocked, and what the pilot must produce.

A public docs preview does not certify a live release. Nothing here authorises one.

## 1. Pilot script

Two participants, run separately, no coaching. Record every hesitation, wrong turn
and point where the participant asks for help.

### Participant A — fresh developer, unaided setup

Goal: get a real request working without being told the steps.

1. Start at the public landing page. Ask: _"What does this product do, and what
   would you do first?"_ Record whether the participant can state the gateway/tool
   split and find signup.
2. Create an account and sign in.
3. Create a workspace, an application and a published policy.
4. Issue a scoped API key.
5. Add a provider connection (BYOK).
6. Make a request from a server using a snippet from `/setup`.
7. Confirm the request appears in activity and usage.

**Measure:** time to first verified request; every point of confusion; whether the
participant understands that the final checklist step completes only on a real
request.

### Participant B — returning developer, diagnosing a denial

Goal: explain a refusal and recover.

1. Given a request refused by a policy gate, find out **which** gate fired.
2. Adjust the policy deliberately, or change the request.
3. Confirm the next request succeeds and the change is visible in the policy diff.

**Measure:** time to correct diagnosis; whether the participant tries a blind retry
(a failure — an uncertain outcome must never invite one); whether the refusal's
reason code is understood.

### Both — demo versus live

Ask each participant to state whether the billing screen moved real money and
whether the demo balance affects their limits. A wrong answer is a labelling
defect, not a user error.

## 2. Readiness record (pre-pilot)

| Gate                            | State                        | Evidence                                       |
| ------------------------------- | ---------------------------- | ---------------------------------------------- |
| Local end-to-end journey        | Ready                        | `test/journey-e2e.test.ts`                     |
| Control-plane security          | Ready                        | `test/security-integration.test.ts`            |
| Support lifecycle               | Ready                        | `test/support-service.test.ts`, `support-http` |
| Operator domain separation      | Ready                        | `test/operator-http.test.ts`                   |
| Onboarding honesty              | Ready                        | `test/onboarding.test.ts`                      |
| Accessibility (automated)       | Ready, zero findings         | `apps/web/test/a11y-responsive.test.ts`        |
| Bundle budget                   | Within budget                | `pnpm bundle:budget`                           |
| Docs conformance                | Ready                        | `packages/docs/test/conformance.test.ts`       |
| **Real first request (live)**   | **Blocked — FO-07**          | Needs provider credentials                     |
| **Real sign-in (live)**         | **Blocked — FO-01**          | Needs an OIDC issuer                           |
| **Real email delivery**         | **Blocked — FO-04**          | Needs sender and domain                        |
| **Usability observation**       | **Not run — needs a person** | This script                                    |
| Screen-reader walkthrough       | Not run — needs a person     | Manual activity                                |
| Field performance (LCP/INP/CLS) | Blocked — FO-05              | Needs a deployed origin                        |

## 3. Backend gates reconciled

| Gate                                       | State                                                  |
| ------------------------------------------ | ------------------------------------------------------ |
| T040 Linux CI e2e                          | Authored, never executed on a remote runner            |
| T047 second hosted family + local endpoint | Blocked on a real provider and endpoint (FO-07)        |
| T049 container image rehearsal             | Blocked: no container engine in this environment       |
| T050 threat suite                          | Passing; multi-replica idempotency limitation recorded |
| T051 package publication                   | Gated on the license decision (FO-06)                  |
| T052 / T053                                | Blocked on T047 and the license decision               |

## 4. Provider budget

The paid-test allowance is **USD 2.00 aggregate** across provider, classifier and
evaluation calls. No call has been made; the budget is untouched. The pilot's live
steps (section 1, participant A step 6) would draw on it, so they must run only
after FO-07 and with the cap enforced — if it is exhausted, the pilot stops and
records an honest incomplete rather than overspending.

## 5. Go / no-go template

Complete this after the pilot. Do not pre-fill it.

| Question                                            | Answer |
| --------------------------------------------------- | ------ |
| Did participant A reach a verified request unaided? |        |
| Time to first verified request                      |        |
| Did participant B diagnose the denial correctly?    |        |
| Any blind retry after an uncertain outcome?         |        |
| Did both understand demo versus live billing?       |        |
| Blocking UX defects found (list)                    |        |
| Blocking backend/security defects found (list)      |        |
| Remaining external gates                            |        |
| Decision: private beta / hold / further work        |        |

**A live release additionally requires the founder's separate approval (FE075).**
This template records readiness; it does not grant it.
