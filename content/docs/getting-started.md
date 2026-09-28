---
title: Getting started
description: What Heimdall is, how a request is routed, and how to make a first verified request.
slug: getting-started
tags:
  - guide
  - setup
version: v1
updated: 2026-09-27
order: 1
---

# Getting started

Heimdall is a routing gateway between your application and one or more model providers. For each
request it selects a model and the tools to expose, under a policy you control, and returns the
decision with reasons.

Heimdall **selects** tools; it does not execute them. Your application stays the executor and the
owner of conversation history.

## How routing works

See [how a request is routed](/docs/concepts/routing) for the eligibility and ranking steps, and
[policies](/docs/concepts/policies) for the quality, latency, egress and budget rules that shape a
decision.

## Make a first request

1. Create a workspace, then an application under **Applications**. Choose its workload profile:
   coding agent, chat or RAG. Application keys are scoped to this application.
2. Add a provider connection under **Connections**, using your own provider key (BYOK).
   Platform-funded inference is a separate, default-off mode.
3. Open **Policies**, review the stored rule and publish an immutable version. The version string
   is the policy reference used in native requests. Candidate restrictions use exact catalog IDs;
   the gateway checks inherited platform restrictions. Publishing does not automatically rebind an
   existing application.
4. Under **API keys**, select the application and issue a key. Save the one-time secret in your
   server environment; the console cannot reveal it again.
5. Open **Route preview** or **Playground** in the same workspace. Choose the application's
   configuration to copy its profile and policy. Use a key issued for that application. Review the
   readiness report: a deployment administrator may need to activate catalog evidence or configure
   the classifier. A configuration report is not a successful live provider test.
6. Prepare a route first if useful. This does not invoke a completion model, but semantic
   classification can still incur a charge. In the playground, choose complete or streaming output
   and explicitly submit one live invocation when ready. No automatic retry is started.
7. Inspect the request under **Activity**. Estimated, confirmed and uncertain costs remain distinct;
   ledger amounts labeled _minor units_ are not dollar amounts. For example, 100 USD minor units
   means USD 1.00. Fractional minor-unit values retain their exact precision.

The playground can export the entered non-secret request as Python, TypeScript or curl. It does
not include your key. Install the source SDK from the setup guide, set `HEIMDALL_BASE_URL`,
`HEIMDALL_API_KEY` and `HEIMDALL_POLICY_REF`, then run the example from your server. Switching
output mode preserves the request fields; the entered playground key is cleared after an attempt.

Language quickstarts:

- [Python quickstart](/docs/guides/quickstart-python)
- [TypeScript quickstart](/docs/guides/quickstart-typescript)

When a request fails, start from the [error reference](/docs/reference/errors).

## What is not available yet

This pre-release includes the public site, documentation and account console. Live inference needs
a configured provider, active catalog and evidence that satisfies your policy. Billing and
payment experiences are demonstrations only: no payment gateway is used and no card details are
collected.
