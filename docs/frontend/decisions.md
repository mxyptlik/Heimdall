# Frontend setup decisions (FE001)

Date: 2026-09-25. Each decision records status, authority, reason and downstream task IDs.
Unresolved items are recorded as **OPEN** with their blocked dependants; no vendor was chosen
silently, and no paid vendor account or publication action is inferred from planning approval.

## Approved decisions

| ID    | Decision                                                                                                                                | Status                                    | Authority                                              | Reason                                                                                                                   | Downstream                      |
| ----- | --------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------- | ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------ | ------------------------------- |
| FD-01 | Frontend is **React + TypeScript + Next.js** (App Router)                                                                               | APPROVED                                  | Explicit user decision 2026-09-24                      | Approved stack; matches the TS-first SDK/DSH ecosystem                                                                   | FE009–FE062                     |
| FD-02 | Google login uses **OIDC authorization-code + PKCE**; Heimdall also owns local email/password credentials and account recovery          | APPROVED (Google client credentials open) | Explicit user decision 2026-09-26                      | Google OIDC verifies identity; local password and challenge storage are required for the explicitly requested email flow | FE015, FE071, FE034             |
| FD-03 | **Original Heimdall identity** (mark, wordmark, palette, copy)                                                                          | APPROVED                                  | Explicit user decision 2026-09-24; assets in `design/` | Avoids borrowed marks/art/fonts                                                                                          | FE004, FE006, FE028–FE030       |
| FD-04 | Billing/payments are **mocked**; no payment gateway, no card data                                                                       | APPROVED                                  | Explicit user decision 2026-09-24                      | Mock UX is in scope; real collection/price plans are undecided                                                           | FE027, FE046; FE063 DEFERRED    |
| FD-05 | Existing **TypeScript backend completes first**, then a separately scoped **Python/FastAPI** migration                                  | APPROVED                                  | User sequencing decision 2026-09-22 (`AGENTS.md`)      | Preserve accepted behavior/contracts; migration independently verified later                                             | all T tasks; migration unscoped |
| FD-06 | **BYOK is the default**; platform-funded inference is a separate, default-off mode                                                      | APPROVED                                  | Scope amendment 2026-09-24                             | Customer-funded provider charges; no implicit platform fallback                                                          | FE070, FE073                    |
| FD-07 | Production admission defaults to **invite-only**, with an email allowlist                                                               | APPROVED                                  | Scope amendment 2026-09-24                             | Founder controls who can register; enforced at verified bootstrap                                                        | FE071                           |
| FD-08 | Total paid test allowance is **USD 2.00 aggregate** (all providers/classifier/retries)                                                  | APPROVED                                  | Scope amendment 2026-09-24                             | Hard cap; no purchase of infrastructure                                                                                  | FE073, FE075                    |
| FD-09 | Login methods: email/password and Google; GitHub remains a planned provider and **Apple optional/disabled**                             | APPROVED                                  | Explicit implementation request 2026-09-26             | First configured social provider is Google; provider credentials remain operator configuration                           | FE015, FE071, FE034             |
| FD-13 | Email verification and recovery use single-use expiring codes; temporary delivery writes codes to gateway logs only in development/test | APPROVED (temporary)                      | Explicit user decision 2026-09-26                      | Lets local account flows be tested before an email service is configured; production rejects console delivery            | FE034, FE051                    |
| FD-10 | **Founder owns** public-release, paid-infrastructure and publication approval                                                           | APPROVED                                  | Scope amendment 2026-09-24                             | No public launch without founder approval                                                                                | FE060, FE062, FE075             |
| FD-11 | Tools are **selected, not executed**; Requests/Activity, not managed tasks                                                              | APPROVED                                  | Product boundary (`CONTEXT.md`, backend readiness §5)  | Keeps executor and history with the caller                                                                               | FE022, FE042, FE044             |
| FD-12 | Session/browser routes are **thin presentation/session adapters**, not a second backend                                                 | APPROVED                                  | User decision 2026-09-24                               | Business rules and persistence stay in the gateway                                                                       | FE009, FE010, FE035             |

## Open items (do not silently choose)

| ID    | Open decision                                              | Blocked dependants                           | When resolved                                          |
| ----- | ---------------------------------------------------------- | -------------------------------------------- | ------------------------------------------------------ |
| FO-01 | Google OAuth Web client ID/secret and exact redirect URL   | Google live acceptance                       | Before live Google login test                          |
| FO-02 | GitHub app credentials                                     | GitHub login (later)                         | When GitHub provider is enabled                        |
| FO-03 | Apple login enablement (default: disabled)                 | optional only                                | FE075, only if requested                               |
| FO-04 | Sender/email service, sending domain, DNS (SPF/DKIM/DMARC) | FE051 live delivery, FE066 notifications     | FE075                                                  |
| FO-05 | Deployment target, domain, secrets storage, access         | FE060                                        | FE075                                                  |
| FO-06 | Project distribution license                               | T051 publication, FE030/FE048 self-host copy | FE075 (founder)                                        |
| FO-07 | Initial real models, provider credentials, local endpoint  | T047, FE070, FE026 live                      | FE075                                                  |
| FO-08 | Classifier (Jev) credentials and funding identity          | T042 live, FE073                             | FE075                                                  |
| FO-09 | Retention values and legal/privacy materials               | FE025, FE050, FE052                          | FE075                                                  |
| FO-10 | Launch admission mode (default: invite-only)               | FE071                                        | FE075 (founder may keep default)                       |
| FO-11 | Verified founder bootstrap (`favoursam49@gmail.com`)       | FE072 operator access                        | FE075 via restricted bootstrap + identity verification |

The earlier decision to avoid Heimdall-owned password hashes is superseded by the user's
2026-09-26 explicit request for local email/password signup, sign-in, verification and recovery.
The temporary console OTP adapter is development/test only; a real transactional email provider
is required before production.

Authority note (updated 2026-09-26): the explicitly configured
`HEIMDALL_OPERATOR_BOOTSTRAP_EMAILS` value grants initial platform access only after the identity
provider asserts that the same email is verified. A mere account/profile email match cannot grant
access. The default founder address is `favoursam49@gmail.com`; remove/override the setting to
disable email bootstrap. Additional operators can be pinned by account ID. Weights/limits/retention
are not guessed here; they are implemented as hooks now and given real values at integration.

## Notes

The original FE decision to avoid Heimdall-owned password hashes is superseded by the user's
2026-09-26 explicit request for local email/password signup, sign-in, verification and recovery.
The temporary console OTP adapter is for development/test only; replacing it with a transactional
email provider remains required before production.

- Deployment domain is presumed `heimdall.local` for metadata only; the real origin is FO-05.
- No framework question is repeated here: FD-01 is settled and needs no reconfirmation.
- The Python/FastAPI migration (FD-05) is **not** started by any frontend task.
