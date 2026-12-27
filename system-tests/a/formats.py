"""Request formats and serving: TL-001 to TL-018."""

import asyncio
import base64
import json
import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
from lib.harness import MODEL, PATHS, Skip, Suite, body_for, run

suite = Suite()
FMTS = ("chat", "responses", "messages")


def code(reply):
    return reply.status_code, reply.json()["error"].get("code")


async def table(t, **env):
    """A workspace on a server with the small hand-written table."""
    await t.clear_model_lists()
    return await t.workspace(await t.start(pool_file=True, **env))


async def recorded(w, reply):
    found = await w.receipt(reply)
    assert found["state"] == "succeeded", found
    assert [a["state"] for a in found["attempts"]] == ["settled"], found["attempts"]
    await w.settled()
    return found


@suite.case("TL-001")
async def chat(t):
    w = await table(t)
    reply = await w.chat()
    assert reply.status_code == 200, reply.text
    assert reply.json()["choices"][0]["message"]["content"] == "hello"
    reply = await w.chat("auto")
    for name in ("heimdall-request-id", "heimdall-model", "heimdall-reason"):
        assert reply.headers.get(name), f"no {name}: {dict(reply.headers)}"
    await recorded(w, reply)


@suite.case("TL-002")
async def responses(t):
    w = await table(t)
    reply = await w.chat("auto", fmt="responses")
    assert reply.status_code == 200 and reply.json()["object"] == "response", reply.text
    await recorded(w, reply)


@suite.case("TL-003")
async def messages(t):
    w = await table(t)
    reply = await w.chat("auto", fmt="messages")
    assert reply.status_code == 200 and reply.json()["type"] == "message", reply.text
    await recorded(w, reply)
    bad = await w.post(PATHS["messages"], {"model": "auto"})
    assert bad.status_code == 400 and bad.json()["type"] == "error", bad.text


@suite.case("TL-004")
async def streaming(t):
    w = await table(t)
    ends = {"chat": "[DONE]", "messages": "message_stop", "responses": "response.completed"}
    for fmt in FMTS:
        reply = await w.chat("auto", fmt=fmt, stream=True)
        assert reply.status_code == 200, reply.text
        assert reply.headers["content-type"].startswith("text/event-stream")
        assert "hello" in reply.text and ends[fmt] in reply.text, f"{fmt}: {reply.text[-200:]}"
        await recorded(w, reply)


@suite.case("TL-005")
async def tools(t):
    w = await table(t)
    call = {"id": "call_abc123", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    function = {"name": "f", "parameters": {"type": "object"}}
    asked = {"role": "user", "content": "use the tool"}

    def reply(request):
        answered = any(m.get("role") == "tool" for m in request["body"].get("messages", []))
        message = {"role": "assistant", "content": "done"} if answered else {
            "role": "assistant", "content": None, "tool_calls": [call]}  # fmt: skip
        choice = {"index": 0, "message": message, "finish_reason": "stop" if answered else "tool_calls"}
        usage = {"prompt_tokens": 9, "completion_tokens": 3, "cost": 0.0001}
        return 200, {"id": "gen-1", "model": "m", "choices": [choice], "usage": usage}, {}

    t.standin.reply = reply
    body = {"model": "auto", "messages": [asked], "tools": [{"type": "function", "function": function}]}
    head = {"Heimdall-Session": "tools"}
    first = await w.post(PATHS["chat"], body, headers=head)
    assert first.status_code == 200, first.text
    said = first.json()["choices"][0]["message"]
    assert said["tool_calls"][0]["id"] == "call_abc123"
    body["messages"] += [said, {"role": "tool", "tool_call_id": "call_abc123", "content": "42"}]
    second = await w.post(PATHS["chat"], body, headers=head)
    assert second.status_code == 200, second.text
    assert t.standin.calls[-1]["body"]["messages"][-1]["tool_call_id"] == "call_abc123"
    assert first.headers["heimdall-model"] == second.headers["heimdall-model"]
    raise Skip("chat round trip passed; Responses, Messages and thinking blocks not scripted")


@suite.case("TL-006")
async def files(t):
    w = await table(t)
    png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\nmade-up").decode()
    content = [{"type": "text", "text": "what is this"}, {"type": "image_url", "image_url": {"url": png}}]
    body = {"model": "auto", "max_tokens": 100, "messages": [{"role": "user", "content": content}]}
    reply = await w.post(PATHS["chat"], body)
    assert reply.status_code == 200, reply.text
    assert reply.headers["heimdall-model"] == "test/strong", "only test/strong reads images"
    named = await w.post(PATHS["chat"], body | {"model": "test/cheap"})
    assert code(named) == (400, "MODEL_CANNOT_READ_THIS"), named.text
    raise Skip("inline image in chat passed; PDFs, links, other formats and the hold size not scripted")


@suite.case("TL-007")
async def sizes(t):
    w = await table(t)
    big = json.dumps(body_for("chat", text="x" * (33 * 1024 * 1024))).encode()
    many = body_for("chat")
    many["messages"] *= 300_001
    for path, body in ((PATHS["chat"], big), (PATHS["chat"], many)):
        try:
            reply = await w.post(path, body)
        except httpx.TransportError:
            continue  # closed while still sending, which is also a refusal
        assert code(reply) == (413, "REQUEST_TOO_LARGE"), f"{reply.status_code} {reply.text[:200]}"
    made = await w.owner.post(w.url("/keys"), json={"name": "x" * 200_000})
    assert made.status_code == 413, f"settings path gave {made.status_code}"
    assert t.standin.calls == []


@suite.case("TL-008", seconds=60)
async def slow_body(t):
    w = await table(t)
    host, port = w.server.url.removeprefix("http://").split(":")
    reader, writer = await asyncio.open_connection(host, int(port))
    head = (f"POST /v1/chat/completions HTTP/1.1\r\nHost: {host}\r\nAuthorization: Bearer {w.key}"
            "\r\nContent-Type: application/json\r\nContent-Length: 500\r\n\r\n{")
    writer.write(head.encode())
    got = await asyncio.wait_for(reader.readuntil(b"}}"), 45)  # headers and body come apart
    writer.close()
    assert b" 408 " in got and b"REQUEST_TOO_SLOW" in got, got[:200]
    assert t.standin.calls == []


@suite.case("TL-009")
async def unknown_field(t):
    w = await table(t)
    reply = await w.chat("auto", wibble=1)
    assert reply.status_code == 200, reply.text
    assert "wibble" in reply.headers.get("heimdall-ignored", "")
    assert "wibble" in json.dumps(await w.receipt(reply))


@suite.case("TL-010")
async def unsupported(t):
    w = await table(t)
    first = await w.chat("auto", fmt="responses", previous_response_id="resp_1")
    assert first.status_code == 400 and "previous_response_id" in first.text, first.text
    hosted = {"type": "web_search_preview"}
    second = await w.chat("auto", fmt="responses", tools=[hosted])
    assert second.status_code == 400 and "web_search" in second.text, second.text
    normal = {"type": "function", "name": "f", "parameters": {"type": "object"}}
    third = await w.chat("auto", fmt="responses", tools=[hosted, normal])
    assert third.status_code == 200, third.text
    assert "web_search" not in json.dumps(t.standin.calls[-1]["body"])


@suite.case("TL-011")
async def replay(t):
    w = await table(t)
    head = {"Idempotency-Key": "same-1"}
    first = await w.chat("auto", headers=head, wibble=1)
    again = await w.chat("auto", headers=head, wibble=1)
    assert again.status_code == 200 and again.content == first.content, again.text
    assert again.headers["heimdall-request-id"] == first.headers["heimdall-request-id"]
    assert again.headers["idempotency-replayed"] == "true"
    for name in ("heimdall-model", "heimdall-reason", "heimdall-ignored"):
        assert name not in again.headers, name
    assert len(t.standin.calls) == 1
    assert (await w.settled())["spent"] == "0.000100000"


@suite.case("TL-012")
async def misuse(t):
    w = await table(t)
    t.standin.delay = 2
    head = {"Idempotency-Key": "same-2"}
    running = asyncio.create_task(w.chat("auto", headers=head))
    await asyncio.sleep(0.8)
    during = await w.chat("auto", headers=head)
    assert code(during) == (409, "REQUEST_IN_PROGRESS"), during.text
    assert (await running).status_code == 200
    other = await w.chat("auto", "another body", headers=head)
    assert code(other) == (422, "IDEMPOTENCY_KEY_REUSED"), other.text
    long = await w.chat("auto", headers={"Idempotency-Key": "k" * 201})
    assert code(long) == (400, "INVALID_REQUEST"), long.text


@suite.case("TL-013")
async def output_limit(t):
    w = await table(t)
    body = {"model": MODEL, "messages": [{"role": "user", "content": "hi"}]}
    assert (await w.post(PATHS["chat"], body)).status_code == 200
    given = t.standin.calls[-1]["body"].get("max_tokens")
    assert given is not None and given <= 8000, f"the offer allows 8000, sent {given}"
    assert (await w.post(PATHS["chat"], body | {"max_tokens": 321})).status_code == 200
    assert t.standin.calls[-1]["body"]["max_tokens"] == 321


@suite.case("TL-014")
async def models(t):
    w = await t.workspace()
    await w.connect("openai", {"openai/gpt-5": ("1", "2"), "openai/gpt-5-mini": ("0.5", "1")})
    found = await w.get("/v1/models")
    names = [m["id"] for m in found.json()["data"]]
    assert names[0].startswith("auto") and "openai/gpt-5" in names, names[:10]
    blocked = await w.routing(blocked=["openai/gpt-5-mini"])
    assert blocked.status_code == 200, blocked.text
    names = [m["id"] for m in (await w.get("/v1/models")).json()["data"]]
    assert "openai/gpt-5-mini" not in names and "openai/gpt-5" in names, names[:10]


@suite.case("TL-015")
async def models_change(t):
    w = await t.workspace(await t.start(HEIMDALL_WORKERS="2"))
    other = await t.workspace(w.server)
    made = await w.connect("openai", {"openai/gpt-5": ("1", "2"), "openai/gpt-5-mini": ("0.5", "1")})
    await other.connect("openai")

    async def listed(who):
        return [m["id"] for m in (await who.get("/v1/models")).json()["data"]]

    async def on_every_worker(check, what):
        for _ in range(8):  # a new connection each time, so both workers are asked
            async with httpx.AsyncClient(base_url=w.server.url) as client:
                auth = {"Authorization": f"Bearer {w.key}"}
                reply = await client.get("/v1/models", headers=auth)
            assert check([m["id"] for m in reply.json()["data"]]), what

    before = await listed(other)
    path = w.url(f"/connections/{made['id']}")
    assert (await w.routing(blocked=["openai/gpt-5-mini"])).status_code == 200
    await on_every_worker(lambda n: "openai/gpt-5-mini" not in n, "blocked model still listed")
    off = await w.owner.put(f"{path}/models-off", json={"model": "openai/gpt-5", "off": True})
    assert off.status_code == 200, off.text
    await on_every_worker(lambda n: "openai/gpt-5" not in n, "turned-off model still listed")
    await w.owner.delete(path)
    await w.routing(blocked=[])
    narrow = await w.new_key(models=["openai/gpt-5"])
    names = [m["id"] for m in (await w.get("/v1/models", key=narrow["key"])).json()["data"]]
    assert "openai/gpt-5-mini" not in names, "narrowed key lists too much"
    assert await listed(other) == before, "another workspace's list changed"


@suite.case("TL-016")
async def catalog(t):
    w = await t.workspace()
    page = (await w.owner.get("/v1/catalog", params={"limit": 2})).json()
    assert page.get("total", 0) > 2 and "next" in page, list(page)
    nxt = (await w.owner.get("/v1/catalog", params={"limit": 2, "offset": 2})).json()
    assert nxt != page
    found = await w.owner.get("/v1/catalog", params={"search": "gpt-5", "limit": 5})
    assert found.status_code == 200 and "gpt-5" in found.text, found.text[:200]
    for extra in ({"can": "tools"}, {"sort": "price"}):
        reply = await w.owner.get("/v1/catalog", params=extra)
        assert reply.status_code in (200, 400), reply.text[:200]
    assert (await w.owner.get("/v1/catalog/tree")).status_code == 200
    out = await t.browser(w.server).get("/v1/catalog/tree")
    assert out.status_code == 401, f"signed out got {out.status_code}"


suite.skip("TL-017", "needs the real agents (Claude Code, Codex, OpenCode) installed and set up")


@suite.case("TL-018")
async def health(t):
    await t.clear_model_lists()
    server = await t.start(pool_file=True)
    assert (await server.client.get("/healthz")).json() == {"status": "ok"}
    admin_name = server.env["HEIMDALL_DATABASE_URL"].rsplit("/", 1)[1]
    base = __import__("os").environ["TEST_DATABASE_URL"]
    import asyncpg

    admin = await asyncpg.connect(base)
    try:
        await admin.execute(f'ALTER DATABASE "{admin_name}" ALLOW_CONNECTIONS false')
        await admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = $1", admin_name
        )
        down = await server.client.get("/healthz")
        assert down.status_code == 200 and down.json() == {"status": "ok"}, down.text
    finally:
        await admin.execute(f'ALTER DATABASE "{admin_name}" ALLOW_CONNECTIONS true')
        await admin.close()
        await server.stop(signal.SIGKILL)


run(suite)
