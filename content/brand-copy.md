# Heimdall voice and claim-evidence register

> Written for the first gateway, removed on 2026-12-24. The voice still holds. The claims below do not: check them against `apps/api/README.md`.

Updated 2026-09-27. This replaces the original green gateway identity after the founder approved the Precision optical bench world and centered panoramic composition. Product behavior, permissions and release decisions remain unchanged.

## Identity and promise

Heimdall is a model gateway for application builders. The promise is **the right model for the work**, constrained by the caller's policy and available evidence. Show the request passing through deliberate choices, like light through an optical bench. Warm paper, orange optical mark, serif display lettering and restrained violet states belong to that idea.

Primary action: **Start building** → /docs/getting-started. Secondary action: **Explore the docs** → /docs. Returning customers: **Sign in** → /workspaces. Explain the product before asking a visitor to understand its internal vocabulary. Console actions use verbs describing their actual effect: create an application, publish a policy, prepare a route, start a live invocation.

Voice: direct, precise and helpful. Describe what the user can accomplish, then explain the condition that matters. Avoid grandiose intelligence claims, jargon-heavy introductions, invented metrics, guaranteed savings or speed, developer task IDs in product copy and empty hype. Use warm, human language for recovery and empty states without joking about failures, security or costs.

## Vocabulary

| Use                                          | Explain or avoid                                                           |
| -------------------------------------------- | -------------------------------------------------------------------------- |
| Gateway                                      | One API between an application and its eligible models                     |
| Candidate                                    | A configured model/endpoint, not an independent intelligence score         |
| Policy                                       | Requirements, allowed candidates and restrictions that govern routing      |
| Quality floor                                | A minimum supported by relevant evidence; not guaranteed answer quality    |
| Expected total cost                          | Estimated costs considered after unsuitable candidates are removed         |
| Selected tools                               | Definitions exposed to the caller; the caller executes them                |
| Coding continuity                            | Keep the model for a continuing task under the implemented rules           |
| Provider connection / BYOK                   | Customer-supplied provider credentials; distinguish from a gateway API key |
| Estimated / reserved / confirmed / uncertain | Preserve the accounting state and reported currency/unit                   |
| Unknown / not measured / stale               | Never replace absent evidence with zero or a support claim                 |
| Fixture / simulated / demo                   | Label illustrative data and demo billing at the point of use               |

RAG does not inherently need tools. Chat and RAG may route per invocation. The application owns retrieval, its agent loop, history, tool execution and side effects. Do not present Heimdall as a workflow engine, prompt manager or tool executor.

## Claims and evidence

These are implementation statements with limits, not a production certification. Re-verify the source when changing copy.

| Claim                                           | Source to verify                                        | Permitted statement and limit                                                                                                                                                 |
| ----------------------------------------------- | ------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Policy-constrained model selection              | Gateway routing/access modules, native route contracts  | Eligibility precedes expected-cost ranking and continuation retention. Live eligibility depends on configured catalog evidence.                                               |
| Tool selection                                  | Gateway tool-selection module, route/tool contracts     | Selects authorized definitions; never executes tools.                                                                                                                         |
| Provider connections                            | Gateway connections module and invocation adapters      | Connection lifecycle with server-side encrypted secrets is implemented. A saved credential does not prove provider/model availability.                                        |
| Continuation retention                          | Routing/semantic rules and decision answers             | Retain by default where continuation applies; no automatic switch on every agent iteration.                                                                                   |
| Route preview                                   | /v1/routes, console route preview action                | No completion-provider invocation. Semantic classification may call its configured service and incur a cost.                                                                  |
| Live invocation                                 | /v1/invocations, invocation coordinator                 | Requires a gateway key, published policy, eligible catalog and permitted provider funding. Show interruption, refusal and uncertainty honestly.                               |
| Cost reporting                                  | Invocation usage service and activity projections       | Preserve exact reported amounts/currency and accounting states. Local decimal regression tests do not establish live usage accuracy.                                          |
| Model profiles                                  | Catalog sources/importers and evaluation plan           | Declared metadata and measured evidence are separate. Synthetic fixtures are not live intelligence evidence.                                                                  |
| Replaceable classification                      | Semantic public port and Jev adapter                    | Jev is the initial adapter. A replacement must satisfy the interface and conformance checks.                                                                                  |
| SDKs                                            | Python/TypeScript SDKs and executable content/examples  | Local installation/build is documented. No unverified registry publication/version is presented as real.                                                                      |
| Password/Google sign-in                         | Identity/password services and /console/v1/auth/methods | Password flow is implemented; Google appears only when configured. External callback needs setup. Development OTPs may be logged on the server; production email is separate. |
| Workspace/platform access                       | Identity, membership and operator guards                | Membership scopes tenant access; email verification grants no platform administrator access.                                                                                  |
| Billing                                         | Demo billing module/console                             | **Demo billing. No real payment or charge.** Demo balances do not grant production funding.                                                                                   |
| Self-hosting                                    | Distribution guides, configuration and migrations       | Local setup is documented. Distribution license and release approval remain founder decisions.                                                                                |
| Savings/quality/latency/reliability percentages | Reproducible held-out/live evidence                     | No public performance number is claimed.                                                                                                                                      |
| Production readiness/availability/certification | End-to-end live checks and founder release approval     | Not claimed. Local tests and a production-mode build do not close release gates.                                                                                              |

## Links, messages and legal content

Every action has a real destination or a visible reason it is unavailable. Copyable examples read secrets from environment variables. Production URLs/package versions remain configurable until verified; no pretend deployment link.

Errors name the failed operation, preserve non-secret information where appropriate and offer recovery. Unknown backend state is unavailable, not an empty list. Secret reveal is one-time, in-memory only, with a copy control and manual fallback.

Legal pages remain clearly labelled draft/unapproved until final text is approved. Support uses the implemented authenticated ticket flow; public help provides documentation and the configured channel without invented service guarantees.

Brand files and real font licenses are in design/brand/brand-guide.md and design/assets-manifest.json. Headings, actions and proof remain semantic HTML.
