# Findings, group a

TL-222 and the try-now pool exhaustion below are fixed in bugfix-3; the cases pass.

## TL-069: no `NO_BACKUP_NOW` when the pinned model's only connection is used up

Passes on 335b8d5.

Expected (test library, and `docs/connection-routing.md`: warns when the pinned model "cannot be
served now"): reading the routing choices shows the warning. Got `"warnings": []`.

Reproduce: `apps/api/.venv/bin/python system-tests/a/connections.py TL-069`. One `opencode-go`
connection with `openai/gpt-5`; pin that model; the stand-in answers 429 `usage_limit_reached` with
`x-ratelimit-reset` an hour ahead; send one `auto` call; `GET /v1/workspaces/{id}/routing`.

Likely cause: `model_listing.servable`, which the warning uses, looks at enabled connections and
refused models but not at used-up plans. The assertion is left as written.

## Note on TL-091 (not counted as a failure)

A call that is not streamed keeps its running slot after the caller leaves, until the provider
answers. The test waits for that answer before it expects the slot back. The library says "slot
freed after finish, cancel or crash"; freeing at once is not what the server does.

## TL-222: two calls that run out on a plan together get no paid fallback at all

Expected: with money for one fallback, one call is served by the paid connection and one is
refused; no holds left. Got: both answer 429 `PROVIDER_BUSY`, the paid connection is never
called. Nothing is overspent and no hold is left. 3 of 3 runs.

Reproduce: `apps/api/.venv/bin/python system-tests/a/money.py TL-222`. Own-key spending on,
`opencode-go` and `openrouter` both with `openai/gpt-5`, own limit 1.5 holds, two calls that are
both at the plan when it answers 429.

Likely cause: a plan attempt's hold counts in `own_held_nanos` (`core.own_part`, migration 0033),
so each call's move to the paid connection is checked while the other's plan hold is still there.
The library's "two plans" cannot be made through the API: a workspace has one plan provider.

## `try-now`: 20 presses at once exhaust the database pool (seen while scripting TL-244)

Not part of TL-244's expectations; the case itself passes. 20 concurrent `try-now` requests from
one owner: 14 answer 503 `DATABASE_BUSY` after about 10 s, and the server's bookkeeping times
out meanwhile. 10 or fewer are fine.

Reproduce: `PRESSES=10 apps/api/.venv/bin/python system-tests/a/plans.py` (two admins, 20 presses).

Likely cause: `connection_routes.try_now` keeps one pool connection (`access().as_member`) while
`store().every` and `plans().request_probe` each take another; the pool holds 10.
