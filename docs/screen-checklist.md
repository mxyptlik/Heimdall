# Screen checklist: trying the console in a real browser

For one person, with made-up data only. No real key is needed, and no provider is called.

Written for commit `89c7df1`. Items marked **[89c7df1 only]** are not in the merged `c7963b9`.

**What was checked while writing this:** on `89c7df1`, the API, the stand-in sign-in, the made-up data and the server replies behind most items were run with `curl`. The website was not installed or run, and nobody has seen these screens. The "you should see" lines come from the code. Note anything that differs.

## 1. Start

You need PostgreSQL 16 on `127.0.0.1:5432`, [uv](https://docs.astral.sh/uv/), Node 24 and pnpm. The dev container has the database. Without it: `docker run -e POSTGRES_HOST_AUTH_METHOD=trust -p 127.0.0.1:5432:5432 postgres:16`.

From the top of the repository:

```bash
mkdir -p /tmp/heimdall-try
(cd apps/api && uv sync)
(cd apps/api && uv run python -c 'import asyncio,asyncpg
async def main():
    c = await asyncpg.connect("postgresql://postgres@127.0.0.1:5432/postgres")
    await c.execute("CREATE DATABASE heimdall_try")
asyncio.run(main())')
```

Save three files. First the settings. Every value is made up. `HTTPS_PROXY` points at a closed port, so the server cannot reach any provider. Keep it.

```bash
cat > /tmp/heimdall-try/env.sh <<'EOF'
export HEIMDALL_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/heimdall_try
export HEIMDALL_API_KEY=made-up-api-key-000000000000
export HEIMDALL_OPERATOR_KEY=made-up-operator-key-000000000
export HEIMDALL_WORKSPACE_ID=server
export HEIMDALL_CAP_USD=0
export OPENROUTER_API_KEY=made-up-not-a-real-key
export HEIMDALL_CONNECTION_SECRET=made-up-connection-secret-000000000000
export HEIMDALL_GOOGLE_CLIENT_ID=made-up-client
export HEIMDALL_GOOGLE_CLIENT_SECRET=made-up-secret
export HEIMDALL_PUBLIC_URL=http://localhost:3000
export HEIMDALL_OIDC_ISSUER=http://127.0.0.1:9100/google
export HEIMDALL_PROVIDER_URL=http://127.0.0.1:9
export HTTPS_PROXY=http://127.0.0.1:9 NO_PROXY=127.0.0.1,localhost
export HEIMDALL_TASK_READER_CHOICES=made-up/decider-a=0.1,made-up/decider-b=0.2
EOF
```

A stand-in for Google sign-in, which signs you in as `made-up-owner@example.com`:

```bash
cat > /tmp/heimdall-try/standin_google.py <<'EOF'
from urllib.parse import parse_qsl, urlencode

import uvicorn
from starlette.requests import Request
from starlette.responses import RedirectResponse

from tests.conftest import Google

google = Google()
google.url = "http://127.0.0.1:9100/google"


async def app(scope, receive, send):
    if scope["type"] != "http":
        return
    if scope["path"] != "/google/authorize":
        return await google.app(scope, receive, send)
    url = str(Request(scope).url)
    back = dict(parse_qsl(scope["query_string"].decode()))["redirect_uri"]
    state, code = google.approve(url, "made-up-owner@example.com", hd="example.com")
    reply = RedirectResponse(f"{back}?{urlencode({'state': state, 'code': code})}")
    await reply(scope, receive, send)


uvicorn.run(app, host="127.0.0.1", port=9100, lifespan="off")
EOF
```

A script that gives the OpenAI connection one model of its own (`openai/gpt-zz-own`), for **[89c7df1 only]** items. Skip it on `c7963b9`.

```bash
cat > /tmp/heimdall-try/seed_lists.py <<'EOF'
# Gives the made-up OpenAI connection one model of its own, without asking any provider.
import asyncio, json, os
from datetime import UTC, datetime, timedelta

from heimdall_api import db
from heimdall_api.catalog import load_catalog
from heimdall_api.offer import Offer
from heimdall_api.workspace_offers import derive


async def main():
    now = datetime.now(UTC)
    offer = Offer.model_validate({
        "connection": "openai", "id": "gpt-zz-own", "name": "Made-up Own Model",
        "kind": "chat", "read_at": now.isoformat(), "maker": "openai",
        "reads": ["text"], "writes": ["text"], "paid_by": "use",
        "limits": {"context": 200000, "output": 8000},
        "can": {"tools": True},
        "doors": [{"format": "chat_completions", "base_url": "https://api.openai.com/v1"}],
        "prices": [{"what": "input", "usd": "1"}, {"what": "output", "usd": "2"}],
    })
    (row,) = derive(load_catalog(), [offer], now.date())
    assert row.card is not None, "the made-up model is not usable"
    pool = await db.connect(os.environ["HEIMDALL_DATABASE_URL"])
    found = await pool.fetch("SELECT id FROM core.connections WHERE provider = 'openai'")
    for (connection,) in found:
        later = now + timedelta(days=5)  # so the server does not read it again meanwhile
        await pool.execute(
            "INSERT INTO core.connection_model_lists"
            " (connection_id, offers, last_success, derived_from, next_due)"
            " VALUES ($1, $2::jsonb, $3, $3, $4) ON CONFLICT (connection_id) DO UPDATE SET"
            " offers = $2::jsonb, last_success = $3, derived_from = $3, next_due = $4,"
            " error_code = NULL, failures = 0, lease_until = NULL, lease_token = NULL",
            connection, f"[{row.offer}]", now, later,
        )
        await pool.execute("DELETE FROM core.connection_models WHERE connection_id = $1", connection)
        await pool.execute(
            "INSERT INTO core.connection_models VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb)",
            connection, row.offer_id, row.names, row.card_name,
            json.dumps({**row.card, "new": True}, default=str), row.offer,
        )
    print("connections given the model:", len(found))
    await pool.close()


asyncio.run(main())
EOF
```

Then three terminals, each starting from the top of the repository:

```bash
# terminal 1: sign-in stand-in
cd apps/api && PYTHONPATH=. uv run python /tmp/heimdall-try/standin_google.py

# terminal 2: API (warnings that a provider could not be reached are expected)
. /tmp/heimdall-try/env.sh && cd apps/api && uv run python -m heimdall_api

# terminal 3: website
pnpm install --frozen-lockfile && pnpm typecheck && pnpm --filter @heimdall/web dev
```

`pnpm typecheck` is there to build the shared packages the website imports.

## 2. Made-up data

Create the workspace (terminal 4, from the top of the repository):

```bash
. /tmp/heimdall-try/env.sh
curl -s -X POST http://localhost:8080/v1/operator/workspaces \
  -H "Authorization: Bearer $HEIMDALL_OPERATOR_KEY" -H 'content-type: application/json' \
  -d '{"name":"Made-up team","owner_email":"made-up-owner@example.com","cap_usd":"1"}'
```

Open `http://localhost:3000/workspaces` (use `localhost`, not `127.0.0.1`) and press **Continue with Google**. No Google page appears; you land in "Made-up team".

On **Connections**, press **Connect an account** three times: OpenAI, OpenCode Go, OpenRouter. Use any made-up API key of 8 or more characters, such as `made-up-key-1`. Never paste a real one.

For **[89c7df1 only]** items, then run this in terminal 4:

```bash
(cd apps/api && uv run python /tmp/heimdall-try/seed_lists.py)
```

Send no model requests. Nothing here needs one.

## 3. Connections: order and conflict

- [ ] You see three rows, and the line "When two connections would serve equally well, the one higher in the list is used."
- [ ] Press the up arrow on the last row. Expect "Saving the order", then "Order saved.". Reload: the order stays.
- [ ] Open Connections in a second tab. Move a row in tab 1. Without reloading tab 2, move a row there. Expect "The connections changed while you were looking, so this order was not saved. Check the list and try again." and tab 2 then shows tab 1's order.

## 4. Connections: model off

- [ ] Press **Models** on the OpenRouter row. Tick one model. Expect "Model turned off.", the count "1 turned off", and after **Done** the row says "Turned off: ...".
- [ ] Open it again and press the cross next to the model. Expect "Model turned on.".
- [ ] Known limit: this list shows only the public catalog, so `openai/gpt-zz-own` cannot be ticked here.

"Not offered" line. No provider is called, so put a refusal in by hand:

```bash
(. /tmp/heimdall-try/env.sh && cd apps/api && uv run python -c 'import asyncio,os,asyncpg
async def main():
    c = await asyncpg.connect(os.environ["HEIMDALL_DATABASE_URL"])
    await c.execute("INSERT INTO core.connection_refusals SELECT id, $$openai/gpt-5.5$$, now() + interval $$1 day$$ FROM core.connections WHERE provider = $$openai$$")
asyncio.run(main())')
```

- [ ] **[89c7df1 only]** (the table is new) Reload. The OpenAI row says "Not offered: openai/gpt-5.5. The provider refused it for this key. Heimdall will try it again after ..." with a time about a day ahead.

## 5. API keys: model picker

Press **Create key**, open **More limits**, choose **Only models I choose**.

- [ ] Search finds catalog models; ticking one adds it under "Chosen models".
- [ ] **[89c7df1 only]** `Made-up Own Model` is first, with badges **New** and **Estimated** and the line "Only on your connections". Make a key with it.
- [ ] **[89c7df1 only] Suspected bug:** open that key's own page. It will probably say `openai/gpt-zz-own (Not available now)` although the model is usable, and **Edit** will mark it the same. That page compares with the public catalog only. Please write down what you see.
- [ ] On `c7963b9` the "Not available now" mark needs a model that has left the catalog; skip it.

## 6. Models page (routing settings)

- [ ] "What matters most?", "Which models may Heimdall use?", "Which connections may Heimdall use?", **Models to never use** and "Keep my data out of training" are there. Press **Save changes** without changing anything: a "Saved." message appears.
- [ ] Choose **Only models I choose** with one catalog model and save. It is refused and asks you to leave at least 2.

Backup warning **[89c7df1 only]**. In this setup the server has read no provider's list, so catalog models count as not servable.

- [ ] Choose two catalog models and save. Expect "Saved. None of the models your choices allow can be served here now, ..." and, after reload, the same text in the notice at the top. On `c7963b9` you only see "Saved. Heimdall can choose from 2 models.".
- [ ] **[89c7df1 only]** Choose **One model only**, pick `Made-up Own Model`, save. No backup warning.

No longer available:

- [ ] **[89c7df1 only]** With that model still pinned, turn the OpenAI connection off and reload Models. The notice says "No longer available: openai/gpt-zz-own.", and the pinned model is marked "No longer available". Turn the connection on again.
- [ ] On `c7963b9`, only the pinned picker carries that mark; on `89c7df1` the Allowed and Never used pickers do too.

Settings changed by someone else:

- [ ] Open Models in two tabs. Save a change in tab 1, then save another in tab 2. Expect "Someone else has changed these settings since. Read them again first." and tab 1's choice is kept.

Stale saved connection target. Save the Models page once, then put one in by hand:

```bash
(. /tmp/heimdall-try/env.sh && cd apps/api && uv run python -c 'import asyncio,os,asyncpg
async def main():
    c = await asyncpg.connect(os.environ["HEIMDALL_DATABASE_URL"])
    await c.execute("""UPDATE core.preferences SET connection_mode = $$only$$, connection_targets = $$[{"kind":"provider","id":"made-up-provider"}]$$""")
asyncio.run(main())')
```

- [ ] Reload Models. A notice says "Heimdall no longer knows made-up-provider. It stays saved and serves nothing until you untick it below. Until you choose another connection, no request can be served."
- [ ] Change only "What matters most?" and save. It saves, and the notice is still there.
- [ ] Choose **Any connection** and save. The notice goes.

## 7. Settings: decision model

- [ ] Under **Decision model**: "Server default" (Now: none, so tasks are not read), "Off", `made-up/decider-a` and `made-up/decider-b` with their prices.
- [ ] Choose `made-up/decider-a`, press **Save**, reload: it stays chosen.
- [ ] Stop the API (terminal 2). Run `. /tmp/heimdall-try/env.sh`, then `export HEIMDALL_TASK_READER_CHOICES=made-up/decider-b=0.2`, then start it again. Settings says "made-up/decider-a is no longer allowed on this server, so tasks are not read. Choose again.".

## 8. Clean up

Stop the three programs (Ctrl+C), then drop the database:

```bash
(cd apps/api && uv run python -c 'import asyncio,asyncpg
async def main():
    c = await asyncpg.connect("postgresql://postgres@127.0.0.1:5432/postgres")
    await c.execute("DROP DATABASE heimdall_try")
asyncio.run(main())')
```

The folder `/tmp/heimdall-try` holds only the three made-up files; delete it when you are done.
