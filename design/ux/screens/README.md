# Screen contracts and responsive rules (FE008)

Date: 2026-09-25. Depends on FE003 (journeys/routes/states), FE005 (permission model) and FE007
(tokens). This file is the content/action/state contract for each screen. It is a design contract,
not visual final art; visual review is FE053/FE054.

## Global rules

- **Layout widths:** 360 / 768 / 1280 / 1440. Content column maxes at 1100px and never causes
  horizontal page overflow; wide tables scroll inside a labelled region.
- **Keyboard order:** skip link → brand → primary nav → page actions → main content → footer. Focus
  is always visible (`--focus-ring`); dialogs trap and restore focus (FE013).
- **State vocabulary:** every data surface supports loading / empty / error / forbidden / stale /
  unavailable / demo / unknown (FE003 §4). Buttons are disabled-with-reason, never silently inert.
- **Density:** marketing uses the wider space steps; the console uses tighter steps with the same
  type scale (FE007). Type never drops below the accessibility floor.
- **Destructive actions:** require an explicit confirmation dialog naming the resource and
  consequence; irreversible actions also require reauthentication where the permission matrix marks
  **†**.
- **Unsaved work:** leaving a dirty policy/tool form prompts; switching workspace clears scoped cache
  and does not carry drafts across tenants.
- **Demo vs live:** mock-billing regions carry a persistent "Demo billing — no charge" label; live
  and demo totals are never merged.

## Screen contracts

### Landing (`/`) — FE029

- **Content:** headline, subhead, routing explanation (conceptual figure + text), quality/constraint
  explanation, coding/chat/RAG entry points, evidence-qualified proof, quickstart preview, FAQ.
- **Primary action:** Start building → `/signup`. **Secondary:** Read the docs → `/docs`.
- **States:** static; the hero image is decorative (`alt=""`) with adjacent text; a reduced-motion
  static equivalent exists. No savings/SLO/provider-support claim.

### Public product / use-case / models / self-host — FE030

- **Content:** workflows and limitations; approved public model evidence with provenance and
  freshness; exact install/distribution status.
- **States:** models page handles empty and stale catalog; self-host lists blocked prerequisites
  explicitly. Public model detail never shows tenant policy or private infrastructure.

### Docs (`/docs`, `/docs/*`) — FE031/FE032/FE033

- **Content:** guide sidebar, TOC/breadcrumb, version notice, language tabs (Python first), copy
  actions, generated API reference, concepts.
- **States:** deep links and history work; no-result search offers recovery (synonyms/suggestions);
  private content is absent. Code copy strips presentation line numbers and never injects a real key.

### Signup / sign-in / callback / recovery — FE034

- **Content:** email/password forms plus configured social methods; required full name; optional
  company/team, role, intended use, short bio. Provider owns passwords/verification/recovery.
- **Actions:** register, sign in, resend verification, recover access, link account.
- **States:** loading, expired/denied/replayed callback, provider outage, already-linked identity.
- **Rules:** no token in URL/referrer/telemetry after callback; terms/consent not prechecked.

### Console shell — FE035

- **Content:** sidebar, workspace/application switcher, breadcrumbs, help, theme. Server permission
  response drives navigation and data.
- **States:** onboarding/empty/error slots; workspace switch clears scoped cache; session expiry
  preserves only safe draft state and routes to sign-in.

### Onboarding — FE036

- **Steps:** workspace/application/profile → policy/readiness → scoped key → server-side example →
  observed first request. Progress is saved idempotently; resumable.
- **Rule:** a synthetic walkthrough is labelled and never satisfies the live activation gate.

### Applications — FE038 — **Keys — FE037**

- Applications: list/detail/create/archive, environment label, policy binding, affected-resource
  preview before changes; stale edit recovers via revision precondition.
- Keys: table (prefix, scope, creator, created/expires/last-used, status); one-time reveal
  (`no-store`, not re-displayable); rotate with overlap; revoke with confirmation.

### Models — FE039 — **Policies — FE040** — **Route preview — FE041**

- Models: filter, accessible compare table, capabilities/context/config identity, eligible/rejected
  reasons, evidence provenance and freshness; unknown ≠ 0; prices include currency/unit/effective
  date.
- Policies: form/JSON toggle with lossless round-trip; inherited restrictions shown; drafts vs active
  versions; diff/impact confirmation; rollback/rebind where authorized; widening rejected server-side.
- Route preview: shows selected/retained candidate, eliminated candidates with reasons, tools, cost
  estimate, policy/catalog versions and degradation. Never calls a completion provider.

### Tools — FE042 — **Connections — FE043** — **Playground — FE047**

- Tools: editor for description/schema/side-effect/version/essential/bundle; import validation;
  selection preview; **no execute action**; untrusted descriptions render as text.
- Connections: redacted configured/unsupported/unavailable states, last-checked, possible cost on
  test; secrets are write-only and masked.
- Playground: explicit live mode under real budgets; stream, stop, error; selected vs actual
  candidate; interruption preserves the prefix; no blind retry of uncertain execution.

### Activity — FE044 — **Usage/limits — FE045** — **Mock billing — FE046**

- Activity: request → decision → attempt timeline; filters; request-ID copy; uncertain never shown as
  success; default metadata-only.
- Usage: time range + timezone, units, currency, confirmed/estimated/reserved/uncertain separated;
  enforcement type shown; chart has a table equivalent; export scoped/redacted/CSV-safe.
- Mock billing: demo plans, checkout (success/decline/pending/cancel/duplicate), payment history,
  watermarked sample statement; a persistent demo label; no real card entry.

### Integrations — FE048 — **Team — FE049** — **Settings — FE050** — **Support — FE067**

- Integrations: context-aware Python/TS/curl snippets with placeholders; unpublished packages
  labelled; DSH verified driver path.
- Team: members/roles, invite/resend/revoke, expired invitations, last-owner protection, role impact
  explained.
- Settings: IdP-managed security controls stated accurately; sessions; scoped audit; retention;
  export/deletion status with consequences and reauthentication.
- Support: submit/list/detail/reply/reopen; internal notes are operator-only and never rendered to a
  customer.

### Platform operator (`/admin/*`) — FE069–FE074

Separate permission domain. Overview, users, tenants/apps, registration, provider health, catalog
evidence, usage/cost separated by funding mode, support inbox, feature registry, security/audit,
release checklist. Real database-backed projections with real empty/unavailable states; paginate;
bound every export.

## Acceptance examples

- Mobile 360px: primary nav collapses to the `<details>` menu; tables scroll in-region; no clipped
  primary actions.
- Forbidden: a Viewer visiting a Developer-only route sees a "your role cannot do this" state, not a
  dead button; the same request via HTTP is denied server-side.
- Stale: a policy save against an outdated revision shows a conflict and preserves the draft.
- Demo: mock checkout success shows "Demo billing — no charge" and leaves real caps unchanged.
- Unknown: an unmeasured model shows `—`/unknown, never `0` or a fabricated number.
