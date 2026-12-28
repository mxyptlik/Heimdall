import asyncio, json, os, re, socket, subprocess, sys, time, uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
import asyncpg, httpx, uvicorn

S = Path(__file__).parent
sys.path.insert(0, str(S / "new/apps/api"))
from tests.conftest import Google, Upstream, free_port  # noqa

OP = "operator-key-for-tests-only"; KEY = "test-key-that-is-long-enough-0001"
MODEL, HOST = "maker/judge-1", "goodhost"
res = {"fail": []}
def check(ok, what, info=""):
    print(("ok   " if ok else "FAIL ") + what, info, flush=True)
    if not ok: res["fail"].append(what)

class Up(Upstream):
    async def _serve(self, path, request, send):
        if "questions" in request:
            judge = "done" in request["questions"]
            said = {"model": request["model"], "provider": "GoodHost",
                    "answers": self.decide(request["state"]),
                    "usage": {"cost": 0.001 if judge else 0, "input_tokens": 9}}
            return await self._reply(send, 200, json.dumps(said).encode())
        if request.get("stream"):
            await self._start(send, 200, "text/event-stream")
            for c in ({"index": 0, "delta": {"content": "ANSWERMARK-"}},
                      {"index": 0, "delta": {"content": "stream"}, "finish_reason": "stop"}):
                await send({"type": "http.response.body", "more_body": True, "body":
                    f"data: {json.dumps({'object':'chat.completion.chunk','choices':[c]})}\n\n".encode()})
            u = {"object": "chat.completion.chunk", "choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12, "cost": 0.0001}}
            await send({"type": "http.response.body", "more_body": True, "body": f"data: {json.dumps(u)}\n\ndata: [DONE]\n\n".encode()})
            return await send({"type": "http.response.body", "body": b""})
        await self._reply(send, 200, self.answer().replace(b"hello \\u0000 there", b"ANSWERMARK whole"))

async def main():
    base = os.environ["TEST_DATABASE_URL"]
    admin = await asyncpg.connect(base)
    name = f"sbs_bugfix_{uuid.uuid4().hex[:8]}"
    await admin.execute(f'CREATE DATABASE "{name}"')
    url = urlunsplit(urlsplit(base)._replace(path=f"/{name}"))
    up, google = Up(), Google()
    target = urlsplit(url); px = {"mode": "ok", "w": set()}
    async def pipe(r, w):
        try:
            while data := await r.read(65536):
                while px["mode"] == "freeze": await asyncio.sleep(0.05)
                w.write(data); await w.drain()
        except OSError: pass
        finally: w.close()
    async def conn(r, w):
        if px["mode"] == "cut": return w.close()
        while px["mode"] == "freeze": await asyncio.sleep(0.05)
        r2, w2 = await asyncio.open_connection(target.hostname, target.port or 5432)
        px["w"] |= {w, w2}
        await asyncio.gather(pipe(r, w2), pipe(r2, w))
    proxy = await asyncio.start_server(conn, "127.0.0.1", 0)
    cred = target.netloc.rsplit("@", 1)[0] + "@" if "@" in target.netloc else ""
    purl = urlunsplit(target._replace(netloc=f"{cred}127.0.0.1:{proxy.sockets[0].getsockname()[1]}"))
    async def app(scope, receive, send):
        await (google if scope["path"].startswith("/google/") else up).app(scope, receive, send)
    port = free_port(); up.url = f"http://127.0.0.1:{port}"; google.url = up.url + "/google"
    up.decide = lambda _: {"task": {"type": "choice", "choice": "translate", "probabilities": {"translate": 0.9}},
                           "done": {"type": "choice", "choice": "yes", "probabilities": {"yes": 0.9}}}
    fake = uvicorn.Server(uvicorn.Config(app, port=port, log_level="critical", lifespan="off"))
    ft = asyncio.create_task(fake.serve())
    while not fake.started: await asyncio.sleep(0.02)
    guard = S / "guard"; guard.mkdir(exist_ok=True)
    (guard / "sitecustomize.py").write_text(
        "import socket\n_g=socket.getaddrinfo\n"
        "def g(h,*a,**k):\n    if h not in (None,'127.0.0.1','localhost','::1','0.0.0.0','::', b'127.0.0.1', b'localhost'): raise OSError('blocked host')\n    return _g(h,*a,**k)\n"
        "socket.getaddrinfo=g\n")
    procs = []; logs = []
    async def start(which, tag, drop=(), p=None, **extra):
        p = p or free_port()
        env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and not k.startswith("HEIMDALL_") and k not in ("DATABASE_URL", "PORT") and "proxy" not in k.lower()}
        env.update({"PYTHONPATH": f"{guard}:{S/which}/apps/api/src", "HEIMDALL_DATABASE_URL": url,
            "HEIMDALL_API_KEY": KEY, "OPENROUTER_API_KEY": "stand-in", "HEIMDALL_WORKSPACE_ID": "sbs",
            "HEIMDALL_CAP_USD": "100", "HEIMDALL_OFFER_INTERVAL_S": "0", "HEIMDALL_PROVIDER_URL": up.url,
            "HEIMDALL_PORT": str(p), "HEIMDALL_REQUESTS_PER_MINUTE": "100000", "HEIMDALL_CONCURRENT_REQUESTS": "1000",
            "HEIMDALL_OPERATOR_KEY": OP, "HEIMDALL_GOOGLE_CLIENT_ID": "our-client", "HEIMDALL_GOOGLE_CLIENT_SECRET": "stand-in",
            "HEIMDALL_PUBLIC_URL": f"http://127.0.0.1:{p}", "HEIMDALL_OIDC_ISSUER": google.url,
            "HEIMDALL_TASK_READER": "nobody/reader", "HEIMDALL_TASK_READER_USD_PER_MILLION": "0.01", **extra})
        for k in drop: env.pop(k)
        env.update({k: v.replace("@P", str(p)) for k, v in extra.items()})
        log = S / f"{tag}.log"; logs.append(log)
        with log.open("wb") as f:
            proc = subprocess.Popen([str(S.parent / "nothing") if False else sys.executable, "-m", "heimdall_api"], env=env, stdout=f, stderr=f, cwd=S)
        procs.append(proc)
        c = httpx.AsyncClient(base_url=f"http://127.0.0.1:{p}", timeout=60, trust_env=False)
        for _ in range(600):
            assert proc.poll() is None, log.read_text()[-3000:]
            try:
                await c.get("/healthz"); c.proc = proc; return c
            except httpx.TransportError: await asyncio.sleep(0.1)
        raise RuntimeError("no start")
    async def stop(c):
        c.proc.terminate(); await asyncio.to_thread(c.proc.wait, 70); await c.aclose()
    db = await asyncpg.connect(url) 
    q = db.fetch
    judge_env = dict(HEIMDALL_JUDGE="on", HEIMDALL_JUDGE_MODEL=MODEL, HEIMDALL_JUDGE_USD_PER_MILLION="0.1",
        HEIMDALL_JUDGE_HOST=HOST, HEIMDALL_JUDGE_PROVIDER_NAME="GoodHost", HEIMDALL_JUDGE_WORKSPACE_USD="1",
        HEIMDALL_JUDGE_SERVER_USD="2", HEIMDALL_JUDGE_SAMPLE="1", HEIMDALL_JUDGE_CAP="1000")
    judged = lambda: [c for c in up.calls if "done" in c.get("questions", {})]
    bad = []
    async def chat(c, key, text="translate hi into French", stream=False):
        r = await c.post("/v1/chat/completions", headers={"Authorization": f"Bearer {key}", "Idempotency-Key": uuid.uuid4().hex} if not stream else {"Authorization": f"Bearer {key}"},
            json={"model": "auto", "stream": stream, "messages": [{"role": "user", "content": text}]})
        if r.status_code != 200 or "ANSWERMARK" not in r.text: bad.append((r.status_code, r.text[:300]))
        return r
    async def person(c, email):
        v = httpx.AsyncClient(base_url=c.base_url, headers={"Origin": str(c.base_url).rstrip("/")}, timeout=30, trust_env=False)
        b = await v.get("/auth/sign-in"); state, code = google.approve(b.headers["location"], email, hd="example.com")
        r = await v.get("/auth/callback", params={"state": state, "code": code}); assert r.status_code == 303, r.text
        return v
    async def workspace(c, email, cap="5"):
        r = await c.post("/v1/operator/workspaces", json={"name": "Acme", "owner_email": email, "cap_usd": cap}, headers={"Authorization": f"Bearer {OP}"})
        assert r.status_code == 201, r.text
        o = await person(c, email); w = r.json()["id"]
        k = await o.post(f"/v1/workspaces/{w}/keys", json={"name": "app"}); assert k.status_code == 201, k.text
        d = k.json(); secret = d.get("secret") or d.get("key")
        return w, o, secret
    async def site(c, person_client, method, path, **kw):
        # the same signed-in person, against another server
        return await person_client.request(method, str(c.base_url).rstrip("/") + path, headers={"Origin": str(c.base_url).rstrip("/"), "Cookie": "; ".join(f"{k}={v}" for k, v in person_client.cookies.items())}, **kw)
    async def quiet():
        for _ in range(200):
            r = await q("SELECT (SELECT count(*) FROM core.requests WHERE state='running') a, (SELECT coalesce(sum(held_nanos),0) FROM core.judge_server_budget) b" if await db.fetchval("SELECT to_regclass('core.judge_server_budget') IS NOT NULL") else "SELECT count(*) a, 0 b FROM core.requests WHERE state='running'")
            if r[0]["a"] == 0 and r[0]["b"] == 0: break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.5)
    async def books(label):
        await quiet()
        held = await db.fetchval("SELECT count(*) FROM core.workspaces WHERE held_nanos<>0")
        diff = await q("SELECT w.id, w.spent_nanos, coalesce((SELECT sum(cost_nanos) FROM core.attempts a WHERE a.workspace_id=w.id),0) s FROM core.workspaces w")
        off = [(r["id"], r["spent_nanos"], int(r["s"])) for r in diff if r["spent_nanos"] != r["s"]]
        check(held == 0 and not off, f"{label}: holds 0, spent = attempt costs", f"held={held} off={off} workspaces={len(diff)}")
    try:
        old = await start("old", "old1", **judge_env)
        mig = lambda: q("SELECT name FROM core.migrations ORDER BY name")
        before = [r["name"] for r in await mig()]
        W, ow, kw = await workspace(old, "sbs-ww@example.com")
        V, ov, kv = await workspace(old, "sbs-vv@example.com")
        r = await site(old, ow, "PUT", f"/v1/workspaces/{W}/routing/judge", json={"on": True, "model": MODEL, "host": HOST}); assert r.status_code == 200, r.text
        for i in range(3): await chat(old, kw); await chat(old, kv, stream=True)
        running = True; during = [0]
        async def serve():
            while running:
                await chat(old, kw); await chat(old, kv, stream=True); during[0] += 2
                await asyncio.sleep(0.05)
        t = asyncio.create_task(serve()); await asyncio.sleep(0.5)
        new = await start("new", "new1", **judge_env)
        await asyncio.sleep(1); running = False; await t
        check([r["name"] for r in await mig()] == before, "no new migration; new started beside old", f"n={len(before)} old calls during={during[0]} bad={len(bad)}")
        async def mixed(n, a, b):
            for i in range(n):
                for c in (a, b):
                    await chat(c, kw); await chat(c, kv, stream=True); await chat(c, KEY)
        await mixed(4, old, new); await books("mixed")
        # seeded history: copies of request rows only, so money is untouched
        async with db.transaction():
            await db.execute("CREATE TEMP TABLE seed ON COMMIT DROP AS SELECT r.* FROM (SELECT * FROM core.requests WHERE workspace_id='%s' LIMIT 1) r, generate_series(1,%d)" % (W, int(os.environ.get("SEED", "10000"))))
            await db.execute("UPDATE seed SET id=gen_random_uuid(), idempotency_key=NULL, response=NULL, response_expires_at=NULL, created_at=now() - random()*interval '25 days'")
            await db.execute("INSERT INTO core.requests SELECT * FROM seed")
        await db.execute("ANALYZE core.requests")
        people = [ow]
        for i in range(5):
            e = f"sbs-m{i}@example.com"
            r = await site(new, ow, "POST", f"/v1/workspaces/{W}/invitations", json={"email": e, "role": "admin"}); assert r.status_code == 201, r.text
            people.append(await person(new, e))
        base_path = f"/v1/workspaces/{W}"
        paths = [f"{base_path}/requests", f"{base_path}/requests/models", f"{base_path}/usage", f"{base_path}/usage?by=model", f"{base_path}/usage?by=connection"]
        async def read(c, who, path):
            t0 = time.monotonic(); r = await site(c, who, "GET", path)
            return r.status_code, time.monotonic() - t0, r.text[:120]
        r = await read(new, ow, paths[2]); print("note one usage read", r[0], round(r[1], 2))
        # what the console asks for: overview 1 read, usage page 1, logs page 2
        pages = [[paths[1], paths[0]], [paths[2]], [f"{base_path}/requests?limit=5"]]
        for users in (3, 6):
            for label, chosen in (("mixed pages", None), ("all on logs", 0)):
                chats = []
                async def during_reads():
                    for i in range(4):
                        for c in (new, old):
                            t0 = time.monotonic(); await chat(c, kw); chats.append(time.monotonic() - t0)
                got, _ = await asyncio.gather(asyncio.gather(*[read(new, p, x) for i, p in enumerate(people[:users]) for x in pages[i % 3 if chosen is None else chosen]]), during_reads())
                codes = [g[0] for g in got]
                check(codes == [200] * len(codes), f"{users} users {label}, {len(codes)} reads at once on new: all 200", f"429={codes.count(429)} max={max(g[1] for g in got):.2f}s chat max={max(chats):.2f}s")
        got = await asyncio.gather(*[read(new, p, x) for p in people for x in paths])
        print("note stress 30 reads: 429 =", sum(g[0] == 429 for g in got), "200 =", sum(g[0] == 200 for g in got), f"max={max(g[1] for g in got):.2f}s")
        got = await asyncio.gather(*[read(c, p, x) for c in (old, new) for p in people[:3] for x in paths])
        check(all(g[0] == 200 for g in got), "old and new reads together: all 200", f"n={len(got)} max={max(g[1] for g in got):.2f}s")
        # blocked key models
        names = [m["id"] for m in (await new.get("/v1/models", headers={"Authorization": f"Bearer {kv}"})).json()["data"] if not m["id"].startswith("auto")]
        k = await site(new, ov, "POST", f"/v1/workspaces/{V}/keys", json={"name": "narrow", "models": names[:1]}); assert k.status_code == 201, k.text
        narrow = k.json().get("secret") or k.json().get("key")
        r = await site(new, ov, "PUT", f"/v1/workspaces/{V}/routing", json={"blocked": names[:1]}); assert r.status_code == 200, r.text
        async def one(c, key, body=None):
            t0 = time.monotonic()
            r = await c.post("/v1/chat/completions", headers={"Authorization": f"Bearer {key}", "content-type": "application/json"}, content=body or json.dumps({"model": "auto", "messages": [{"role": "user", "content": "translate hi"}]}))
            return r, time.monotonic() - t0
        (rn, _), (ro, _) = await one(new, narrow), await one(old, narrow)
        check(rn.status_code == 403 and "KEY_HAS_NO_MODEL" in rn.text, "new: blocked key models answer 403", f"new={rn.status_code} old={ro.status_code}")
        await chat(new, kv); await chat(old, kv)
        # unterminated text full of quotes
        r, d = await one(new, KEY, b'{"model":"auto","x":"' + b'\\"' * 100000)
        check(r.status_code == 400 and d < 2, "unterminated input refused quickly on new", f"{r.status_code} {d:.2f}s")
        await mixed(2, old, new); await books("mixed again")
        await stop(new)
        for i in range(3): await chat(old, kw); await chat(old, kv, stream=True); await chat(old, KEY)
        await books("rollback to old")
        new = await start("new", "new-again", **judge_env)
        await mixed(2, new, old); await books("new again")
        srv = await db.fetchrow("SELECT sum(held_nanos) h, sum(spent_nanos) s FROM core.judge_server_budget")
        jc = await db.fetchval("SELECT coalesce(sum(cost_nanos),0) FROM core.judgements")
        check(srv["h"] == 0 and srv["s"] == jc and jc > 0, "judge hold 0, spend = judge costs", f"{srv['s']} {jc}")
        check(not bad, "every chat answered 200", f"bad={bad[:3]}")
        await stop(new); await stop(old)
        errs = []; leak = []
        for log in set(logs):
            text = log.read_text(errors="replace")
            if True:
                errs += [f"{log.name}: {l[:200]}" for l in text.splitlines() if re.search(r"Traceback|ERROR|request not judged|blocked host", l)]
            if re.search("ANSWERMARK|hk_wrong|" + re.escape(KEY), text): leak.append(log.name)
        check(not errs, "no errors in logs", f"{len(errs)} {errs[:5]}")
        check(not leak, "no text or keys in logs", str(leak))
        print("chats+reader+judge calls:", len(up.calls), "judge:", len(judged()))
    finally:
        for p in procs:
            if p.poll() is None: p.kill(); p.wait()
        px["mode"] = "ok"; proxy.close()
        await db.close(); await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)'); await admin.close()
        fake.should_exit = True; fake.force_exit = True; await ft
        print("FAILED:", res["fail"])
asyncio.run(main())
