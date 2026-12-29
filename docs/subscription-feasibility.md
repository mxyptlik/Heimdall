# Subscription feasibility: provider plans as connections

**Decision record — 2026-12-25.** Status: decided. This records whether consumer and
plan subscriptions can back a Heimdall provider connection. It expands the decisions
summarised in `docs/connection-routing.md` ("Subscriptions and provider accounts") and
the note in `docs/model-schema.md` ("Not yet"); neither document is changed by this one.

## Context

Heimdall stores provider credentials encrypted per workspace, decrypts them on the
server for use, and lets several members' requests go through one workspace connection.
A subscription is only feasible here if its provider permits that arrangement: a
long-lived credential the workspace can hold and use server-side, and terms that allow
requests from other people and other tools to flow through it. The findings below are
from the completed local feasibility research, dated 2026-12-25.

## Decision summary

| Provider / plan | Fits the workspace gateway? | Decision | Use instead |
| --- | --- | --- | --- |
| OpenAI ChatGPT plans (Plus, Pro, Business, Enterprise) | No | Not supported as a provider connection | OpenAI Platform API key; eligible plans can claim API credits into a linked organisation |
| Anthropic Claude Pro / Max | No | Not supported as a provider connection | Anthropic Console API key; Max/Ultra/Team may claim monthly API credits into a linked Console organisation |
| OpenCode Go | Yes | Supported as a plan connection (baseline) | Encrypted single bearer API key (`oc_sk_...`) and the official plan usage endpoint |

## OpenAI ChatGPT plans — does not fit

### What exists

OpenAI offers official Sign in with ChatGPT (SIWC) OAuth. There is also a Codex
access-token path for organisations.

### Why it does not fit

- **Terms:** SIWC terms require tokens to remain local and under the user's control.
  They forbid general-purpose API access for other tools, pooling or sharing, and using
  one user's subscription for another user's requests. A workspace-shared encrypted
  gateway that decrypts the token server-side and serves other members' requests
  conflicts with all of these.
- **Headless operation:** signing in requires a browser on `127.0.0.1`, and using the
  result without that browser means manually transferring credentials. There is no
  supported unattended server sign-in.
- **Codex access tokens:** available only to Business and Enterprise workspaces, and
  they are not general OpenAI API credentials. OpenAI directs API use to the public API
  platform, not the backend-api endpoints used by the ChatGPT client.

### Limits and renewal

Limits are error-based only. The documented signal is HTTP 429 with "subscription sharing
usage limit exceeded". There is no documented usage endpoint, so Heimdall cannot read
remaining quota or a reset time, and must not infer when the limit resets.

### What to use instead

Connect an OpenAI Platform API key through the encrypted workspace connections. Owners
of eligible Pro or Business plans can claim API credits into a linked OpenAI
organisation and then use the ordinary platform key.

### Sources

- https://developers.openai.com/siwc/token-sharing-open-source
- https://developers.openai.com/siwc/sign-in
- https://developers.openai.com/siwc/models-and-inference
- https://developers.openai.com/siwc/errors-and-recovery
- https://developers.openai.com/siwc/self-hosted-vms
- https://developers.openai.com/siwc/preview-limitations
- https://openai.com/policies/sign-in-with-chatgpt-terms
- https://developers.openai.com/codex/auth
- https://developers.openai.com/codex/enterprise/access-tokens
- https://developers.openai.com/api/docs/guides/chatgpt-api-credits

## Anthropic Claude Pro / Max — does not fit

### What exists

Claude.ai subscriber accounts and OAuth sign-in used by Anthropic's native Claude apps
and Claude Code. Anthropic also offers monthly Claude Platform API credits for some paid
plans.

### Why it does not fit

- **Terms:** Anthropic prohibits third-party apps that offer Claude.ai login, route
  requests through Free/Pro/Max/Ultra plan credentials, or collect, store or intermediate
  Claude.ai credentials or session tokens. Heimdall storing a Claude.ai token and
  serving workspace traffic through it is exactly the prohibited arrangement.
- **OAuth scope:** the OAuth flow is for subscribers using Anthropic's native Claude and
  Claude Code products, not a credential for third-party products.
- **Products and the Agent SDK:** Anthropic directs third-party products and the Agent
  SDK to Anthropic Console API keys or cloud providers.
- **Agent SDK subscription credit:** subscription credit for the Agent SDK is paused and
  not available.

### Limits and renewal

For Console API keys, rate limits are reported by error and rate-limit headers on API
responses. There is no subscription usage API available to third-party apps.

### What to use instead

Connect an Anthropic Console API key. Max, Ultra and Team subscribers may claim monthly
Claude Platform API credits into a linked Console organisation; Pro is not eligible.
Those credits are spent with the normal Console API key. Linked billing does not include
Claude Pro/Max subscription plans; API usage is billed separately from the consumer
subscription.

### Sources

- https://code.claude.com/docs/en/legal-and-compliance
- https://support.claude.com/en/articles/13189465-log-in-to-your-claude-account
- https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan
- https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans
- https://support.claude.com/en/articles/9876003-why-is-claude-api-usage-billed-separately-from-my-paid-claude-plan
- https://support.claude.com/en/articles/18467110

## OpenCode Go — fits, supported baseline

### Why it fits

OpenCode Go is reached with a single bearer API key (`oc_sk_...`). The official
documentation covers using Go with other coding agents and gateways, so a workspace
holding the key encrypted and making requests on its behalf is within the supported use.
There is no browser sign-in or user-specific session token to route.

### Usage endpoint

`GET https://opencode.ai/inference/go/v1/usage` with `Authorization: Bearer <key>` returns:

```json
{
  "usage": {
    "rolling": { "status": "ok", "percent": 0, "resetsAt": "ISO8601" },
    "weekly": { "status": "ok", "percent": 0, "resetsAt": "ISO8601" },
    "monthly": { "status": "ok", "percent": 0, "resetsAt": "ISO8601" }
  }
}
```

- Each window has `status` (`"ok"` or `"rate-limited"`), `percent` (0 to 100) and
  `resetsAt` (ISO 8601).
- `rolling` is the 5-hour window, `weekly` resets Monday 00:00 UTC, and `monthly` follows
  the billing cycle.
- An invalid key returns 401. A key without Go entitlement returns 403
  `EntitlementError`.

Serving responses also carry plan information under `usage.opencode`: `billing_source`
(`free`, `balance`, `go`, `go-plus` or `byok`), `list_cost` and `allowance`.

### Sources

- https://opencode.ai/docs/console/go
- https://opencode.ai/docs/console/api/inference

## Implementation implications for Heimdall

- **No subscription sign-in:** do not add subscription OAuth flows, session-token
  connections or "Sign in with ChatGPT/Claude" buttons.
- **Platform keys:** OpenAI and Anthropic are connected only with ordinary platform API
  keys, stored through the existing encrypted workspace connections
  (`core.connections`).
- **Plan usage:** OpenCode Go is the plan connection whose remaining allowance and
  renewal time come from the provider's usage endpoint. OpenAI and Anthropic limits are
  learned only from error and header observations on real calls.
- **No guessed renewals:** where a provider gives no reset time, record the limit
  without inventing one; use the documented growing-wait behaviour.
- **Spending cap:** the workspace spending cap continues to apply to paid usage,
  including any fallback from a plan to a paid connection.
- **Monthly API credits:** OpenAI and Anthropic plan credits are used through ordinary
  platform keys and linked billing. They need no special connection type; the existing
  key-based offer and usage handling applies.

## Cross-references

- `docs/connection-routing.md` — "How we know what is left" (per-connection usage
  sources), "When a plan runs out" (paid fallback and spending cap), and "Subscriptions
  and provider accounts" (the shorter decision text).
- `docs/model-schema.md` — "Not yet" (connections page, plan usage display, and
  subscriptions not planned).
