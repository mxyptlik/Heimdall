"""Cases nobody else had scripted: TL-111, 121, 127, 140 (after sending), 175 (API) and 215."""

import asyncio
import ssl
import subprocess
import uuid
from email import message_from_bytes, policy

from _common import Suite, Workspace, expect, fresh_database, paused_stream, person, run, stream, wait
from lib.harness import API_KEY, OPERATOR_KEY, PATHS, body_for

suite = Suite()
OPERATOR = {"Authorization": f"Bearer {OPERATOR_KEY}"}


async def env_owner(t, w):
    """The server's own workspace has no site member, so make `w`'s owner one directly."""
    await t.sql(
        "INSERT INTO core.members (workspace_id, account_id, role)"
        " SELECT 'env', account_id, 'owner' FROM core.members WHERE workspace_id = $1", w.id)  # fmt: skip


@suite.case("TL-111", 120)
async def server_key_and_workspace(t):
    # Its own database: once the key is replaced, a server with the old one may not start.
    usual = t.database_url
    async with fresh_database(t) as t.database_url:
        try:
            await _server_key(t)
        finally:
            t.database_url = usual


async def _server_key(t):
    server = await t.start()
    w = await t.workspace(server)
    await env_owner(t, w)
    env = Workspace(t, server, "env", w.owner)
    expect(await env.chat(key=API_KEY), 200)
    await server.stop()
    new_key = "system-test-server-key-000000000002"
    server = await t.start(HEIMDALL_API_KEY=new_key)
    w2 = await t.workspace(server)
    env = Workspace(t, server, "env", w2.owner)
    expect(await env.chat(key=API_KEY), 401)
    expect(await env.chat(key=new_key), 200)
    await env_owner(t, w2)
    name = expect(await w2.owner.get("/v1/workspaces/env"), 200).json()["name"]
    reply = await w2.owner.post("/v1/workspaces/env/delete", json={"typed": name})
    expect(reply, 409, "SET_BY_ENVIRONMENT")
    changed = await server.client.patch(
        "/v1/operator/workspaces/env", json={"status": "suspended"}, headers=OPERATOR)  # fmt: skip
    expect(changed, 204)
    expect(await env.chat(key=new_key), 403, "WORKSPACE_SUSPENDED")
    await server.stop()
    server = await t.start(HEIMDALL_API_KEY=new_key)
    env = Workspace(t, server, "env", w2.owner)
    expect(await env.chat(key=new_key), 403, "WORKSPACE_SUSPENDED")


class TlsMail:
    """A mail service on 127.0.0.2: `tls` at once, `starttls`, or `plain` with neither."""

    def __init__(self, mode, context):
        self.mode, self.context, self.sent, self.clear = mode, context, [], []

    async def talk(self, reader, writer):
        secure = self.mode == "tls"
        writer.write(b"220 ready\r\n")
        while line := await reader.readline():
            word = line[:4].upper()
            if not secure:
                self.clear.append(word)
            if word == b"EHLO":
                more = b"250-STARTTLS\r\n" if self.mode == "starttls" and not secure else b""
                writer.write(b"250-stand-in\r\n" + more + b"250 AUTH PLAIN\r\n")
            elif word == b"STAR" and self.mode == "starttls":
                writer.write(b"220 go\r\n")
                await writer.drain()
                await writer.start_tls(self.context)
                secure = True
            elif word == b"AUTH":
                writer.write(b"235 ok\r\n")
            elif word == b"DATA":
                writer.write(b"354 go\r\n")
                raw = await reader.readuntil(b"\r\n.\r\n")
                text = message_from_bytes(raw[:-5], policy=policy.default)
                self.sent.append((secure, text.get_content()))
                writer.write(b"250 ok\r\n")
            elif word == b"QUIT":
                writer.write(b"221 bye\r\n")
                break
            else:
                writer.write(b"250 ok\r\n")
        writer.close()


async def invite(w, email=None):
    email = email or f"invited-{uuid.uuid4().hex[:8]}@gmail.com"  # made up
    return await w.owner.post(w.url("/invitations"), json={"email": email}), email


@suite.case("TL-121", 150)
async def invitations(t):
    none = {"HEIMDALL_SMTP_HOST": "", "HEIMDALL_SMTP_PORT": "", "HEIMDALL_MAIL_FROM": ""}
    w = await t.workspace(await t.start(**none))
    reply, email = await invite(w)
    assert expect(reply, 201).json() == {"emailed": False}, reply.text
    expect(await w.owner.delete(w.url(f"/invitations/{email}")), 204)
    for n in range(49):  # the cancelled one still counts: 50 in the day
        expect((await invite(w))[0], 201)
    expect((await invite(w))[0], 429, "TOO_MANY_INVITATIONS")

    cert, key = t.folder / "mail.pem", t.folder / "mail.key"
    made = subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
         "-subj", "/CN=127.0.0.2", "-addext", "subjectAltName=IP:127.0.0.2",
         "-addext", "keyUsage=digitalSignature,keyCertSign,keyEncipherment",
         "-keyout", str(key), "-out", str(cert)], capture_output=True)  # fmt: skip
    assert made.returncode == 0, made.stderr[-300:]
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    for port, mode, sends in ((465, "tls", True), (587, "starttls", True), (587, "plain", False)):
        mail = TlsMail(mode, context)
        listener = await asyncio.start_server(
            mail.talk, "127.0.0.2", port, ssl=context if mode == "tls" else None)  # fmt: skip
        try:
            server = await t.start(
                HEIMDALL_SMTP_HOST="127.0.0.2", HEIMDALL_SMTP_PORT=str(port),
                HEIMDALL_SMTP_USERNAME="made-up", HEIMDALL_SMTP_PASSWORD="made-up",
                SSL_CERT_FILE=str(cert))  # fmt: skip
            w = await t.workspace(server)
            mail.sent.clear()
            mail.clear.clear()
            reply, _ = await invite(w)
            assert expect(reply, 201).json() == {"emailed": sends}, f"{mode}: {reply.text}"
            assert [secure for secure, _ in mail.sent] == ([True] if sends else []), mode
            assert not {b"AUTH", b"MAIL", b"DATA"} & set(mail.clear), f"{mode}: {mail.clear}"
            await server.stop()
        finally:
            listener.close()


@suite.case("TL-127", 90)
async def suspend(t):
    server = await t.start(
        HEIMDALL_OWN_KEY_SPEND="on", HEIMDALL_TASK_READER="nobody/reader",
        HEIMDALL_TASK_READER_USD_PER_MILLION="0.01")  # fmt: skip
    w = await t.workspace(server)
    gate = asyncio.Event()
    t.standin.script = paused_stream(gate)
    async with stream(w, model="openai/gpt-5-mini") as running:
        assert running.status_code == 200
        pieces = running.aiter_bytes()
        first = await anext(pieces)
        changed = await server.client.patch(
            f"/v1/operator/workspaces/{w.id}", json={"status": "suspended"}, headers=OPERATOR)  # fmt: skip
        expect(changed, 204)
        for reply in (
            await w.chat(),
            await w.owner.post(w.url("/connections"),
                               json={"provider": "openai", "api_key": "sk-made-up-000000"}),
            await w.owner.post(w.url("/keys"), json={"name": "n"}),
            await w.owner.post(w.url(f"/keys/{w.key_id}/replace"), json={}),
            (await invite(w))[0],
        ):  # fmt: skip
            expect(reply, 403, "WORKSPACE_SUSPENDED")
        expect(await w.owner.patch(w.url(""), json={"name": "Renamed"}), 204)
        expect(await w.owner.put(w.url("/own-key-limit"), json={"limit_usd": "1"}), 204)
        expect(await w.owner.put(w.url("/routing/reader"), json={"choice": "off"}), 200)
        gate.set()
        whole = first + b"".join([piece async for piece in pieces])
    assert b"[DONE]" in whole, whole[-300:]


@suite.case("TL-140", 90)
async def left_after_sending(t):
    w = await t.workspace()
    t.standin.delay = 3
    body = body_for("chat", "openai/gpt-5-mini")
    call = asyncio.create_task(w.server.client.post(
        PATHS["chat"], json=body, headers={"Authorization": f"Bearer {w.key}"}))  # fmt: skip
    await wait(lambda: t.standin.calls, what="the provider call")
    call.cancel()
    await asyncio.gather(call, return_exceptions=True)
    await asyncio.sleep(4)
    usage = await w.settled()
    assert float(usage["spent"]) == 0.0001, usage
    assert t.standin.abandoned == 0, "the provider call was dropped"


ON = {
    "HEIMDALL_TASK_READER": "nobody/reader",
    "HEIMDALL_TASK_READER_USD_PER_MILLION": "0.01",
    "HEIMDALL_JUDGE": "on",
    "HEIMDALL_JUDGE_MODEL": "maker/judge-1",
    "HEIMDALL_JUDGE_USD_PER_MILLION": "0.1",
    "HEIMDALL_JUDGE_HOST": "goodhost",
    "HEIMDALL_JUDGE_PROVIDER_NAME": "GoodHost",
    "HEIMDALL_JUDGE_WORKSPACE_USD": "1",
    "HEIMDALL_JUDGE_SERVER_USD": "2",
}


@suite.case("TL-175", 90)
async def consent(t):
    w = await t.workspace(await t.start(**ON))
    url = w.url("/routing/judge")
    on = {"on": True, "model": "maker/judge-1", "host": "goodhost"}
    expect(await w.owner.put(w.url("/routing/reader"), json={"choice": "default"}), 200)
    (row,) = await t.sql("SELECT judge_model FROM core.preferences WHERE workspace_id = $1", w.id)
    assert row["judge_model"] is None, "choosing a reader turned the judge on"
    for role in ("developer", "viewer"):
        who, _, _ = await person(t, w, role)
        expect(await who.put(url, json=on), 403)
        expect(await who.put(url, json={"on": False}), 403)
    admin, admin_id, _ = await person(t, w, "admin")
    for who, body in ((w.owner, on), (admin, {"on": False})):
        expect(await who.put(url, json=body), 200)
    (row,) = await t.sql(
        "SELECT judge_model, judge_by, judge_at FROM core.preferences WHERE workspace_id = $1", w.id)  # fmt: skip
    me = (await admin.get("/auth/me")).json()["id"]
    assert row["judge_model"] is None and str(row["judge_by"]) == me and row["judge_at"], dict(row)


@suite.case("TL-215", 90)
async def headers_and_cookies(t):
    w = await t.workspace()
    client = w.server.client
    replies = [
        await client.get("/healthz"), await client.get("/readyz"), await client.get("/nowhere"),
        await client.get("/v1/usage", headers={"Authorization": "Bearer wrong"}),
        await w.get("/v1/usage"), await w.get("/v1/models"), await w.chat(),
        await w.chat(stream=True), await w.owner.get("/auth/me"),
        await w.owner.get(w.url("/keys")), await client.get("/v1/catalog"),
    ]  # fmt: skip
    wrong = []
    for reply in replies:
        path = reply.request.url.path
        assert reply.headers.get("x-content-type-options") == "nosniff", path
        wanted = "public, max-age=300" if path == "/v1/catalog" else "no-store"
        if reply.headers.get("cache-control") != wanted:
            kind = reply.headers.get("content-type", "")
            wrong.append((path, kind, reply.headers.get("cache-control")))
    for public, secure in ((None, False), ("https://heimdall.example", True)):
        server = await t.start(**({"HEIMDALL_PUBLIC_URL": public} if public else {}))
        begun = await t.browser(server).get("/auth/sign-in", params={"return_to": "/"})
        cookies = begun.headers.get_list("set-cookie")
        assert cookies, begun.text
        for cookie in cookies:
            flags = cookie.lower()
            assert "httponly" in flags and ("; secure" in flags) == secure, cookie
            assert cookie.startswith("__Host-") == secure, cookie
    assert not wrong, f"not the expected Cache-Control: {wrong}"


run(suite)
