# Final activation checklist (FE075)

This is the single batch of external inputs and live checks that turns the local
build into a released product. It is written to be executed once, in order, with no
secret value recorded in this repository.

**This document does not authorise a release.** Activation requires the founder's
separate, explicit approval at step 6.

## 0. Preconditions

- Every FE card that can be completed locally is complete or has a recorded defect.
- The full suite passes with a disposable database.
- The USD 2.00 paid-test allowance is untouched.

```bash
TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5434/heimdall_test pnpm test
pnpm --filter @heimdall/web test
pnpm --filter @heimdall/docs test
pnpm bundle:budget
node scripts/check-boundaries.mjs
```

## 1. Collect the inputs (one batch, no values committed)

Record only where each value is stored, never the value itself.

| #   | Input                                                  | Variable / location                                    | Status |
| --- | ------------------------------------------------------ | ------------------------------------------------------ | ------ |
| 1   | OIDC issuer, client id/secret, redirect URIs           | `HEIMDALL_OIDC_*`                                      | ☐      |
| 2   | Google and GitHub app credentials                      | IdP configuration                                      | ☐      |
| 3   | Apple login (optional, default **off**)                | IdP configuration                                      | ☐      |
| 4   | Sender, sending domain, SPF/DKIM/DMARC                 | `HEIMDALL_SUPPORT_RECIPIENT` + mail provider           | ☐      |
| 5   | Deployment target, domain, secret store                | platform configuration                                 | ☐      |
| 6   | Project distribution license                           | repository `LICENSE`                                   | ☐      |
| 7   | Provider credentials, initial models, local endpoint   | provider connection (BYOK)                             | ☐      |
| 8   | Classifier credentials and funding identity            | `HEIMDALL_JUDGE=jev`, `JEV_*`                          | ☐      |
| 9   | Retention values and reviewed legal/privacy text       | `management.retention_policy`, `/legal/*`              | ☐      |
| 10  | Launch admission mode (default **invite-only**)        | `admission.config`                                     | ☐      |
| 11  | Founder sign-in through the selected identity provider | verified email in `HEIMDALL_OPERATOR_BOOTSTRAP_EMAILS` | ☐      |

## 2. Verify founder operator access

1. Configure the selected identity provider and sign in with the founder address
   listed in `HEIMDALL_OPERATOR_BOOTSTRAP_EMAILS` (`favoursam49@gmail.com` by default).
2. Complete the provider's email verification. Heimdall admits this verified
   bootstrap identity even while ordinary signup is invite-only and recognizes it
   as the initial platform operator; no account-ID copy or gateway restart is needed.
3. Confirm the operator console loads at `/admin` and a normal workspace owner
   still receives **403** from the operator API.

The configured string alone grants no authority; the provider must return a verified
identity whose email matches it.

## 3. Bounded live verification (USD 2.00 cap)

Run each check once. Stop immediately if the cap is reached and record an honest
incomplete.

| #   | Check                                   | Expected                                             |
| --- | --------------------------------------- | ---------------------------------------------------- |
| 1   | Real sign-in, sign-out, session revoke  | Session ends; the revoked browser must sign in again |
| 2   | Create workspace/application/policy/key | Real rows; the key secret is shown once              |
| 3   | Add a BYOK provider connection          | Secret never returned; readiness flips to ready      |
| 4   | **One real authorized request**         | `completed`; activity and usage record it            |
| 5   | Revoke the key, retry                   | **403**                                              |
| 6   | A policy refusal                        | The refusal names the gate that fired                |
| 7   | Real ticket notification                | Delivered to the configured mailbox                  |
| 8   | Operator: flag change, admission mode   | Audited; a protected invariant returns 422           |
| 9   | Mock checkout success/decline           | No real money; the real limit is unchanged           |

### Budget discipline

- Before each provider call, note the cumulative spend.
- If the cap would be exceeded, **stop**. An incomplete verification is acceptable;
  overspending is not.
- Record every call's outcome, including failures.

## 4. Run the usability pilot

Execute [usability-pilot-and-readiness.md](usability-pilot-and-readiness.md) with a
real participant and complete its go/no-go template. A pilot finding that blocks
first success blocks release.

## 5. Re-synchronise status and evidence

1. Re-run every gate in section 0 and record the results in `brain.md`.
2. Update each card to DONE only where live evidence now exists.
3. Leave a card open if its live check did not run. Do not mark it DONE on the
   strength of local evidence.
4. Record any provider, quality or deployment evidence that is missing as a release
   blocker rather than a note.

## 6. Founder release approval

**Required before any public activation.** Approval is a separate, explicit act.

| Question                                             | Answer |
| ---------------------------------------------------- | ------ |
| All section 3 checks passed?                         |        |
| Budget within the USD 2 cap?                         |        |
| Pilot go/no-go = go?                                 |        |
| License decision recorded (FO-06)?                   |        |
| Reviewed privacy notice and terms published (FO-09)? |        |
| Admission mode confirmed (invite-only or public)?    |        |
| Rollback rehearsed on the target?                    |        |
| **Approved to activate publicly?**                   |        |

If any answer is no, activation does not proceed. Unresolved provider, quality or
deployment evidence blocks release; it does not become a false DONE.

## 7. Activate

Only after step 6:

1. Deploy per [deployment-runbook.md](deployment-runbook.md).
2. Run the post-deploy smoke test.
3. Set the admission mode for the chosen stage.
4. Confirm `/health/ready` is green and `/metrics` is **not** public.
5. Record the activation in `brain.md` with the date and the evidence.
