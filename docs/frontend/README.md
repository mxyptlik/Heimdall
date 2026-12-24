# Heimdall frontend build resources

> These are records of the first website, its console and its gateway, all removed. For the website as it is, see [apps/web](../../apps/web/README.md).

Current local redesign: 2026-09-27. Start with the [redesign handoff](redesign-handoff-2026-09-27.md), [verification record](redesign-verification-2026-09-27.md) and [execution ledger](redesign-execution-plan.md). Public, auth, docs, console and admin presentation is implemented and locally verified; real auth/provider, database and release gates remain separate. The approved warm optical-bench identity supersedes the original green brand specification. Authentication now includes Heimdall-owned email/password plus configured Google OIDC; production delivery and actual Google callback verification remain open.

The resources below retain the original 2026-09-24 planning baseline and later amendments. Current FE status belongs to the implementation-plan cards; original TODO counts and vendor assumptions are historical, not current completion claims.

1. [Implementation plan](implementation-plan.md): dependency-based FE task cards with their current statuses, dependencies, owned artifacts, work and acceptance evidence. The execution protocol supports continuing through all ready work without a separate prompt for each task.
2. [Product, design and brand specification](product-design-and-brand.md): client journeys, page inventory, original visual direction, branding deliverables, documentation structure, security boundaries and release criteria.
3. [Backend readiness](backend-readiness.md): source-backed endpoint inventory and integration gaps that must be resolved before the client console can represent live functionality.

Approved choices: React + TypeScript + Next.js; email/password and Google OIDC authentication; founder-approved optical-bench identity; billing/payments/limits/usage with mock payments and no payment gateway. Exact commercial prices remain undecided. Current implementation and live limitations are documented in the handoff and account/API map.

Keep frontend progress in the FE cards and [brain.md](../../brain.md). Existing T tasks remain governed by the [backend implementation plan](../history/implementation-plan.md). Complete the current TypeScript backend before its separately planned Python/FastAPI migration. Do not move domain logic into Next.js server actions or infer backend completion from a polished interface.

Continue from the current card statuses rather than restarting completed FE001–FE004 work. Vendor or release decisions block only affected work. Existing approved stack choices do not need reconfirmation. Live inference, publication and deployment require their own concrete release evidence and applicable authorization.

4. [Account, support and API/storage map](account-support-api-map.md): mandatory email/password access, profile fields, platform support ownership, ticket workflow and persistence coverage.

Latest scope amendment: [platform controls and final activation](platform-control-and-activation.md) supersedes earlier operator-only provider credentials and early external-input blockers. Default BYOK, full platform dashboard, scoped feature controls and final activation are required.
