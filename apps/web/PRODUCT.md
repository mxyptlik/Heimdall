# Heimdall

<!-- impeccable:product-schema 1 -->

> Written for the first gateway, removed on 2026-12-24. For what works today, see the root `README.md`.

## Platform

web

## Users

Confirmed by the founder's product discussion and approved redesign brief: AI application teams, developers building coding agents, chat and RAG applications, individual developers, and enterprise teams. The first coding integration is DeepSeek Harness. Public visitors evaluate the product; signed-in members configure workspaces/applications; platform administrators manage admission, flags, budgets and support.

## Product Purpose

Select and invoke a suitable model under the caller's requirements without paying for capability the task does not require. Optionally select a filtered set of authorized tools. The caller executes those tools and owns its application/agent loop.

## Positioning

Heimdall joins policy constraints, model profiles, quality evidence and expected-cost ranking in a gateway. Semantic request classification is replaceable; Jev is the initial adapter. Coding continuations retain the current model by default where the implemented rules apply. Chat/RAG can route per invocation without tools.

## Operating Context

Existing React/TypeScript/Next.js frontend and TypeScript modular-monolith gateway, separate Python and TypeScript SDKs, local Docker dependencies and source-based self-hosting. The founder explicitly requires finishing the TypeScript build before migrating the backend to Python/FastAPI. Native and OpenAI-compatible contracts are distinct and must remain accurate.

## Capabilities and Constraints

Accounts support the implemented email/password and Google/OIDC paths. Local password credentials are salted hashes. Verification/recovery delivery is temporarily server logs in development; live Google/email/database lifecycle checks remain external gates. A verified ordinary account is not automatically a platform administrator.

Workspaces contain applications, keys, connections, policies and tool definitions. BYOK is the default funding path; platform funding is separately authorized. Payment experiences are simulated and never grant real inference funds. Current catalog fixtures are not certified live model data. Unknown evidence is unknown, not zero or verified support.

Heimdall does not execute tools, plan agent workflows, manage prompts, verify model outputs or silently relax hard requirements. Formal task IDs, compound splitting, speculative model races and the separately deferred features remain outside this redesign. No production publication, deployment, paid inference, legal approval or license choice is authorized by the redesign. The aggregate live-test budget is USD 2 and remains untouched here.

## Brand Commitments

The founder confirmed the name Heimdall, clear truthful product copy, original assets, no green identity, expressive premium warm neutrals with orange/violet, distinctive typography and sculptural graphics. Public pages may be highly immersive; docs and operational interfaces prioritize comprehension and task completion. These are founder commitments; visual specification belongs in the surface briefs and finished DESIGN.md.

## Evidence on Hand

CONTEXT.md, brain.md, canonical contracts and implemented SDKs; frontend/backend plans and review records; copy-and-redesign source audit; local-only test history; source-owned brand files; model-catalog PDF describing current versus planned evidence. No verified savings percentages, production uptime promises, customer testimonials, paid plans, security certifications, approved legal notices or populated production catalog may be invented.

## Product Principles

- Preserve caller control and enforce authorization at the server boundary.
- Explain suitability and expected cost without guarantees that the evidence cannot support.
- Make first success actionable and distinguish local/demo state from verified live state.
- Keep private data, credentials and internal documentation private.
- Record changes and verification honestly; a polished interface is not release approval.

## Accessibility & Inclusion

The approved master prompt requires keyboard/touch operation, legible contrast, reduced-motion support, responsive layouts and clear form/error semantics. Content must remain useful when graphics or JavaScript are unavailable.
