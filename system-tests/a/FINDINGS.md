# Findings, group a

## TL-069: no `NO_BACKUP_NOW` when the pinned model's only connection is used up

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
