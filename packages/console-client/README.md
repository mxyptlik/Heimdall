# @heimdall/console-client — typed `/console/v1` transport (FE012)

Browser-safe typed client for the gateway's management API. It is a thin adapter: no business rules,
no persistence, and no secrets in `localStorage`/`sessionStorage`. Authentication is the browser
session cookie (`credentials: 'include'`); it never sends a bearer API key.

## Usage

```ts
import { createConsoleClient } from '@heimdall/console-client';

const client = createConsoleClient({
  baseUrl: process.env.NEXT_PUBLIC_CONSOLE_API ?? '', // same-origin by default
  onSessionExpired: () => location.assign('/signin?reason=expired'),
});

const session = await client.getSession();
if (!session.ok && session.error.requiresSignIn) return; // route to sign-in
if (session.ok) render(session.value.workspaces);
```

## Behaviour guarantees

- **Typed results.** Every call returns `ConsoleResult<T>`: `{ ok: true, value, requestId, simulated }`
  or `{ ok: false, error: ConsoleClientError }`. Errors carry the contract code, HTTP status,
  retryability and request id.
- **No silent mocks.** `createFixtureFetch` requires `enabled: true` and stamps every response with
  `x-heimdall-simulated: true`, which surfaces as `result.simulated`. A fixture response can never be
  mistaken for live data.
- **No auto-retry of money or mutations.** The transport performs one request. It never retries a
  mutation or live inference; retry policy belongs to the caller.
- **Cancellation.** Pass an `AbortSignal` (or rely on the timeout) and a cancelled request returns a
  typed non-retryable error rather than throwing.
- **Request correlation.** A client `x-request-id` is sent; the server's `x-request-id` is returned.
- **One method per operation.** All 36 `/console/v1` operations from `@heimdall/console-contracts`
  have a method.

## Fixtures

`defaultFixtureRoutes()` covers every console surface with redacted data, and `emptyFixtures` plus
`errorRoute()` provide empty/forbidden/stale states for UI work. Fixtures contain no secrets, prompts
or real identifiers.

## Commands

```bash
pnpm --filter @heimdall/console-client typecheck
pnpm --filter @heimdall/console-client test
```
