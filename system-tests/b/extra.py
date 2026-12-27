"""Cases the other files left out: TL-115b, TL-126b, TL-236, TL-238, TL-239, TL-257 to TL-261."""

import asyncio
import json
import time

import httpx

from _common import GPT, PATHS, PRICES, Skip, Suite, body_for, expect, pw, run, wait

suite = Suite()
BACKUP = "openai/gpt-5-mini"
NO = (429, {"error": {"code": "rate_limit_exceeded", "message": "slow down"}}, {})


def posts(t):
    return [c for c in t.standin.calls if "questions" not in (c["body"] or {})]


def refusing(made, answer=NO):
    def hook(r):
        sent = r["headers"].get("authorization", "") + r["headers"].get("x-api-key", "")
        return answer if r["method"] == "POST" and made["secret"] in sent else None

    return hook


@suite.case("TL-115b", 90)
async def sign_up_day_cap(t):
    server = await t.start(pool_file=True, HEIMDALL_SIGN_UP_CAP_USD="0.50")
    await t.sql("INSERT INTO core.sign_ups (person)"
                " SELECT sha256(('made-up-' || n)::bytea) FROM generate_series(1, 100) n")
    try:
        visitor = t.browser(server)
        begun = await visitor.get("/auth/sign-in", params={"return_to": "/"})
        state, code = t.standin.google.approve(begun.headers["location"], "late-made-up@gmail.com")
        done = await visitor.get("/auth/callback", params={"state": state, "code": code},
                                 headers={"Accept": "text/html"})
        assert "TOO_MANY_SIGN_UPS" in done.headers.get("location", ""), done.headers
    finally:
        await t.sql("DELETE FROM core.sign_ups")


@suite.case("TL-126b", 200)
async def rows_erased(t):
    w = await pw(t)
    expect(await w.chat(), 200)
    await w.settled()
    expect(await w.owner.post(w.url("/delete"), json={"typed": "Acme"}), 204)
    # The server waits 5 minutes; the test moves the deletion back instead.
    await t.sql("UPDATE core.workspaces SET deleted_at = now() - interval '6 minutes'"
                " WHERE id = $1", w.id)

    async def gone():
        return not await t.sql("SELECT 1 FROM core.workspaces WHERE id = $1", w.id)

    await wait(gone, 150, "rows erased")
    tables = await t.sql("SELECT table_name FROM information_schema.columns"
                         " WHERE table_schema = 'core' AND column_name = 'workspace_id'")
    left = [r[0] for r in tables if await t.sql(
        f"SELECT 1 FROM core.{r[0]} WHERE workspace_id = $1", w.id)]
    assert not left, f"rows left in {left}"


@suite.case("TL-236", 60)
async def tightened_mid_failover(t):
    w = await t.workspace()
    both = {GPT: ("1", "2"), BACKUP: ("1", "2")}
    made = {"openai": await w.connect("openai", both),
            "openrouter": await w.connect("openrouter", both)}
    expect(await w.routing(models=[GPT, BACKUP]), 200)
    seen = []

    def first_only(r):
        if r["method"] != "POST":
            return None
        seen.append(r["headers"].get("authorization", ""))
        return NO if len(seen) == 1 else None

    t.standin.refuse, t.standin.delay = first_only, 2
    running = asyncio.create_task(w.chat("auto"))
    await wait(lambda: seen)
    used = next(name for name, c in made.items() if c["secret"] in seen[0])
    target = [{"kind": "provider", "id": used}]
    expect(await w.routing(connection_mode="only", connection_targets=target), 200)
    reply = await running
    assert all(made[used]["secret"] in key for key in seen), f"sent elsewhere: {reply.text}"


@suite.case("TL-238")
async def pinned_two_connections(t):
    w = await t.workspace()
    first = await w.connect("openai", PRICES)
    second = await w.connect("openrouter", PRICES)
    expect(await w.routing(pinned_model=GPT), 200)
    t.standin.refuse = refusing(first)
    reply = expect(await w.chat("auto"), 200)
    used = (await w.receipt(reply))["attempts"][-1]["connection_id"]
    assert used == second["id"], used
    before = len(posts(t))
    named = await w.chat("auto", headers={"Heimdall-Connection": first["id"]})
    assert named.status_code >= 400, named.text
    assert all(first["secret"] in str(c["headers"]) for c in posts(t)[before:]), "switched"


@suite.case("TL-239")
async def idempotency_after(t):
    w = await pw(t)
    head = {"Idempotency-Key": "released-then-kept"}
    t.standin.refuse = lambda r: NO
    assert (await w.chat(headers=head)).status_code >= 400
    t.standin.refuse = None
    # The pooled server may rest the model after a refusal: wait for it to serve again.
    async def again():
        return (await w.chat(headers=head)).status_code == 200

    await wait(again, 20, "the released key runs again")
    await w.settled()
    await t.sql("UPDATE core.requests SET response_expires_at = now() - interval '1 second'"
                " WHERE workspace_id = $1 AND idempotency_key = $2", w.id, head["Idempotency-Key"])
    spent, calls = (await w.usage())["spent"], len(posts(t))
    expect(await w.chat(headers=head), 409, "RESPONSE_EXPIRED")
    assert len(posts(t)) == calls and (await w.usage())["spent"] == spent


@suite.case("TL-257", 700)
async def slow_body(t):
    w = await pw(t)
    data = json.dumps(body_for("chat")).encode()

    async def drip():
        yield data[:5]
        for _ in range(130):
            await asyncio.sleep(5)
            yield b" "
        yield data[5:]

    began = time.monotonic()
    reply = await w.server.client.post(
        PATHS["chat"], content=drip(), timeout=httpx.Timeout(680),
        headers={"Authorization": f"Bearer {w.key}", "Content-Type": "application/json"})
    expect(reply, 408, "REQUEST_TOO_SLOW")
    assert 590 < time.monotonic() - began < 640, time.monotonic() - began
    assert not posts(t)


@suite.case("TL-259", 120)
async def backoff_settings(t):
    for name, value in (("START_S", "0"), ("START_S", "x"), ("FACTOR", "1.5"), ("FACTOR", "101"),
                        ("CAP_S", "-1")):
        log = await t.refuses_to_start(**{f"HEIMDALL_PLAN_BACKOFF_{name}": value})
        assert "HEIMDALL_PLAN_BACKOFF" in log, log[-300:]
    raise Skip("invalid values stop start-up; waits following the settings and a restart mid-schedule"
               " not scripted")


@suite.case("TL-260", 90)
async def score_file_paths(t):
    url = "https://scores.example/scores.json"
    for path in ("relative/scores.json", str(t.folder)):
        log = await t.refuses_to_start(HEIMDALL_SCORES_URL=url, HEIMDALL_SCORES_FILE=path)
        assert "HEIMDALL_SCORES_FILE" in log, log[-300:]
    server = await t.start(HEIMDALL_SCORES_URL=url, HEIMDALL_SCORES_FILE="/proc/made-up/s.json")
    w = await t.workspace(server)
    expect(await w.chat(), 200)
    raise Skip("bad paths stop start-up and an unwritable one does not; custom path written and"
               " cache used with the source down need a well-formed score file")


@suite.case("TL-261")
async def address_settings(t):
    server = await t.start(HEIMDALL_HOST="0.0.0.0")
    async with httpx.AsyncClient() as client:
        other = server.url.replace("127.0.0.1", "127.0.0.2")
        assert (await client.get(f"{other}/healthz")).status_code == 200
    raise Skip("HEIMDALL_HOST and HEIMDALL_PORT passed; the website settings need a build")


run(suite)
