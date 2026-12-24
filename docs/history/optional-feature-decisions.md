# Optional-feature decisions: T054 and T055

Date: 2026-09-26. Both cards are marked optional by the backend plan, and both
state their acceptance in terms of **recording a decision**, not forcing an
implementation:

- **T054** — "low benefit means leave it disabled and record the result, not force implementation."
- **T055** — "Explicit feature decision and policy are recorded before activation;
  production default remains off."

This document is that record. Neither feature is implemented, by decision.

## T054 — Tool/final-decision cache and semantic-prior experiment

**Decision: not implemented. Disabled.**

### Why

The card's own precondition is "only after correctness cases pass", and its
acceptance requires "measurable net latency/cost benefit with no quality or
authorization regression". Neither can be established without live provider
traffic, which needs FO-07 and would draw on the bounded test budget. Running a
reuse experiment against a fake provider would produce a number that means
nothing, which is exactly the false-evidence trap the plan warns against.

### What already exists instead

- The **feature cache** (`understanding/application/cache.ts`) is bounded and
  tested (`caches.test.ts`, `cache-bounds.test.ts`); F18/F19 were addressed.
- The **exact-reuse** semantics the card wants to compare against are already the
  behaviour: a cache key is versioned and eligibility is re-checked.
- Provider responses and failures are **never** cached, which the card requires.

### Conditions to revisit

Implement only if a measured benefit appears after FO-07, with:

1. an exact key including policy version, catalog revision and tool-set version;
2. fresh eligibility re-checked on every hit;
3. an independent disable switch;
4. no caching of provider responses or failures;
5. a recorded net benefit with no quality or authorization regression.

If the measured benefit is low, the correct outcome is to leave it disabled and
record that — which is the current state.

## T055 — F11 exploration policy review

**Decision: exploration remains disabled by default. No experiment is run.**

### Why

The card revisits the founder's explicit asterisk. It requires "authorized
tenants, eligible low-risk tasks, spend/traffic caps, stop conditions, offline
comparison and reviewed promotion" and forbids "high-risk or unverified
hard-capability exploration". Running any exploration needs live traffic and the
classifier budget (FO-08), and its acceptance says production default stays off.

### Recorded policy

| Question                    | Decision                                                      |
| --------------------------- | ------------------------------------------------------------- |
| Production default          | **off**                                                       |
| Who may enable it           | A platform operator, per tenant, via the feature registry     |
| Eligible tasks              | Low-risk only; high-risk is never eligible                    |
| Hard-capability exploration | Not permitted                                                 |
| Spend cap                   | The workspace hard cap applies; exploration gets no exemption |
| Stop condition              | Any quality-floor or budget refusal stops the exploration     |
| Promotion                   | Requires reviewed offline evidence; never automatic           |
| Offline comparison          | Not run; requires live traffic and is not on the release path |

The feature registry already enforces deny-wins evaluation across
platform/region/tenant/user, and a protected safety invariant cannot be disabled
by any scope. Exploration would be a declared flag, off unless an operator turns
it on for a named tenant — never on by default.

### What is explicitly not claimed

No exploration experiment has been run, no offline comparison exists, and no
promotion path has been exercised. The default-off state is the deliverable.

## Classification

Both cards are classified **DEFERRED** in the backend plan: they are explicitly
outside the current release, their implementation is not required for it, and
their own acceptance criteria are satisfied by the decisions recorded here. No
implementation was added, and none is implied.
