---
title: Model profiles and evidence
description: Understand what the catalog knows, where its data comes from, and why metadata alone cannot qualify a model.
slug: concepts/model-profiles
tags:
  - concepts
  - models
  - evidence
version: v1
updated: 2026-09-27
order: 13
---

# Model profiles and evidence

A model profile describes a configured candidate: a model, its provider endpoint and the evidence
used to decide whether it fits a request. It is more than a model name or a public benchmark score.
The catalog supplies facts; classification describes the request; a policy determines which facts
and evidence are required.

## Read a model profile

| Field                       | What it tells you                                              | What it does not establish                               |
| --------------------------- | -------------------------------------------------------------- | -------------------------------------------------------- |
| Identity and version        | Which model/configuration the candidate represents             | That two similarly named endpoints are interchangeable   |
| Modalities and capabilities | Declared or verified input/output support, tools and reasoning | Guaranteed correctness for an individual request         |
| Context and output capacity | The accepted request/output bounds                             | That a large context always improves quality             |
| Price and unit              | Input/output pricing, currency and effective date              | The final bill before tokens and other costs are known   |
| Quality evidence            | Results for a specified workload and evaluation method         | One universal intelligence number                        |
| Latency and reliability     | Measured timing/success with sample size and conditions        | Guaranteed speed or availability on a different endpoint |
| Provenance and freshness    | Source, observation date and snapshot revision                 | That old or conflicting data is safe to treat as current |

An unknown value stays unknown. A declared capability, provider price and measured result are
different evidence types. A benchmark cannot substitute for a missing hard capability or grant
permission to send data to a provider.

## Where the data comes from

Heimdall's approved source approach combines:

- **OpenRouter catalog and pricing:** candidate identities, declared metadata and price schedules.
- **Official provider documentation:** supported modalities, capabilities, restrictions and limits.
- **Held-out coding evaluations:** workload-specific quality, latency, reliability and cost.
- **Public benchmarks:** supporting evidence with attribution and methodology.
- **Artificial Analysis:** optional enrichment, subject to available tier access and permitted use.

These sources require identity/version mapping, validation and freshness handling before their
records are published as a catalog snapshot. Importing metadata does not automatically qualify
every model for production routing. Conflicting source records are investigated or quarantined;
they must not silently overwrite trusted evidence.

## How the classifier and catalog work together

For a coding request, the classifier may identify a continuing task, its intent, risk and tool
needs. Heimdall combines those features with explicit request requirements, available tools and
the effective policy. It then removes candidates that fail required capabilities, context capacity,
quality evidence, latency/reliability limits, allowed destinations or budget rules.

Among remaining candidates, routing considers expected total cost. Continuation rules can retain
the current candidate. Jev is the initial semantic adapter; replacing it does not change the
catalog's facts or the policy's authority. See [routing](/docs/concepts/routing).

## Fixture versus live catalog

This pre-release can show synthetic fixtures to exercise deterministic routing and interface states.
Fixture records are not live provider availability or measured model intelligence. The console
labels catalog status and evidence freshness; a saved provider connection alone does not turn
fixtures into a trusted live catalog.

A real invocation requires a permitted provider, a published policy, an active catalog snapshot
and enough evidence for every hard requirement. Missing evidence can produce a typed refusal.
Do not lower a quality floor merely to make an unknown model appear eligible.

## Before enabling live inference

1. Configure the provider and candidate identities that your policy allows.
2. Import and validate source metadata/prices with their actual units and dates.
3. Publish relevant held-out evidence, preserving methodology and sample size.
4. Resolve aliases and conflicts, then activate the intended catalog snapshot.
5. Check policy eligibility in [route preview](/console/routes). Preview may call the configured
   classifier; it does not invoke a completion model.
6. Run an explicitly authorized, budgeted invocation and inspect
   [activity and cost](/docs/concepts/activity-and-cost).

Live source setup, paid evaluations and release approval remain separate activation work. The model
browser's comparison is a read of available evidence, not a certification or a routing override.
