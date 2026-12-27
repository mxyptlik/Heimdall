"""The website and a real browser, for the screen files. See RUN.md.

One API server, one `next start` and one headless Chromium per file. All data is made up.
"""

import asyncio
import atexit
import json
import os
import signal
import subprocess
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from starlette.requests import Request
from starlette.responses import RedirectResponse

from lib import harness
from lib.harness import OPERATOR_KEY, ROOT, Skip

API_PORT = int(os.environ.get("SCREENS_API_PORT", "8611"))  # baked into the web build
WEB_PORT = int(os.environ.get("SCREENS_WEB_PORT", "3611"))
BUILD = os.environ.get("HEIMDALL_WEB_BUILD_DIR", ".next-system")
WEB = f"http://localhost:{WEB_PORT}"
APP = ROOT / "apps" / "web"
CAUGHT = ("console", "pageerror")


class Site:
    api = None  # harness Server
    web: subprocess.Popen | None = None
    play = None
    browser = None


site = Site()


def _kill() -> None:
    for process in (site.web, site.api.process if site.api else None):
        if process and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL) if process is site.web else process.kill()
            except OSError:
                pass


atexit.register(_kill)


def _sign_in_page(t) -> None:
    """Let the stand-in show Google's page: it signs in whoever the `who` cookie names."""
    google = t.standin.google
    if getattr(google, "has_page", False):
        return
    token_app = google.app

    async def app(scope, receive, send):
        if scope["path"] != "/google/authorize":
            return await token_app(scope, receive, send)
        request = Request(scope)
        asked = str(request.url)
        state, code = google.approve(asked, request.cookies.get("who", "nobody@gmail.com"))
        back = request.query_params["redirect_uri"]
        await RedirectResponse(f"{back}?state={state}&code={code}")(scope, receive, send)

    google.app, google.has_page = app, True


async def start_api(t, **env: str):
    was = harness.free_port
    harness.free_port = lambda: API_PORT
    try:
        settings = {
            "HEIMDALL_PUBLIC_URL": WEB,
            "HEIMDALL_OWN_KEY_SPEND": "on",
            "HEIMDALL_TASK_READER_CHOICES": "made-up/decider-a=0.1,made-up/decider-b=0.2",
            "HEIMDALL_JUDGE": "on",
            "HEIMDALL_JUDGE_MODEL": "made-up/judge",
            "HEIMDALL_JUDGE_USD_PER_MILLION": "0.1",
            "HEIMDALL_JUDGE_HOST": "made-up-host",
            "HEIMDALL_JUDGE_WORKSPACE_USD": "0.1",
            "HEIMDALL_JUDGE_SERVER_USD": "0.5",
            **env,
        }
        server = await t.start(**settings)
    finally:
        harness.free_port = was
    t._servers.remove(server)  # it outlives the case
    return server


def start_web(**env: str) -> subprocess.Popen:
    dev = os.environ.get("SCREENS_DEV") == "1"  # `next dev`, for writing cases without a build
    if not dev and not (APP / BUILD / "BUILD_ID").exists():
        raise Skip(f"no website build in apps/web/{BUILD}; see system-tests/c/RUN.md")
    clean = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
    settings = {
        **clean,
        "HEIMDALL_API_URL": f"http://127.0.0.1:{API_PORT}",
        "HEIMDALL_WEB_BUILD_DIR": BUILD,
        "HEIMDALL_SITE_URL": WEB,
        "NEXT_TELEMETRY_DISABLED": "1",
        **env,
    }
    return subprocess.Popen(
        ["node_modules/.bin/next", "dev" if dev else "start", "-p", str(WEB_PORT)],
        cwd=APP,
        env=settings,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


async def wait_web() -> None:
    async with httpx.AsyncClient() as client:
        for _ in range(300):
            try:
                await client.get(f"{WEB}/trust", timeout=20)
                return
            except httpx.TransportError:
                await asyncio.sleep(0.1)
    raise AssertionError("the website did not start")


async def stop_web() -> None:
    if site.web and site.web.poll() is None:
        os.killpg(site.web.pid, signal.SIGTERM)
        site.web.wait(20)


async def up(t):
    """Start whatever is not running yet."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        raise Skip("playwright is not installed; see system-tests/c/RUN.md") from None
    _sign_in_page(t)
    if site.api is None or site.api.process.poll() is not None:
        site.api = await start_api(t)
    if site.web is None or site.web.poll() is not None:
        site.web = start_web()
        await wait_web()
    if site.browser is None:
        site.play = await async_playwright().start()
        site.browser = await site.play.chromium.launch()
    return site


class Person:
    """Someone signed in, both as an API client (for setting up) and by name for browsers."""

    def __init__(self, t, client: httpx.AsyncClient, email: str) -> None:
        self.t, self.client, self.email = t, client, email


async def person(t, email: str = "") -> Person:
    email = email or f"person-{uuid.uuid4().hex[:8]}@gmail.com"
    client = t.browser(site.api)
    client.headers["Origin"] = WEB
    begun = await client.get("/auth/sign-in", params={"return_to": "/"})
    assert begun.status_code == 303, begun.text
    state, code = t.standin.google.approve(begun.headers["location"], email)
    done = await client.get("/auth/callback", params={"state": state, "code": code})
    assert done.status_code == 303, done.text
    return Person(t, client, email)


class Team:
    def __init__(self, id: str, name: str, people: dict) -> None:
        self.id, self.name, self.people = id, name, people
        self.path = f"/workspaces/{id}"
        self.api = f"/v1/workspaces/{id}"
        self.secret = ""
        self.key_id = ""

    @property
    def owner(self) -> Person:
        return self.people["owner"]


async def team(t, roles=("owner",), name: str = "Made-up team", cap: str = "5") -> Team:
    await up(t)
    email = f"owner-{uuid.uuid4().hex[:8]}@gmail.com"  # invited by making the workspace
    body = {"name": name, "owner_email": email, "cap_usd": cap,
            "requests_per_minute": 100000, "concurrent_requests": 1000}  # fmt: skip
    headers = {"Authorization": f"Bearer {OPERATOR_KEY}"}
    made = await site.api.client.post("/v1/operator/workspaces", json=body, headers=headers)
    assert made.status_code == 201, made.text
    owner = await person(t, email)
    found = Team(made.json()["id"], name, {"owner": owner})
    for role in roles:
        if role == "owner":
            continue
        email = f"{role}-{uuid.uuid4().hex[:8]}@gmail.com"
        sent = await owner.client.post(
            f"{found.api}/invitations", json={"email": email, "role": role}
        )
        assert sent.status_code == 201, sent.text
        found.people[role] = await person(t, email)
    key = await owner.client.post(f"{found.api}/keys", json={"name": "setup"})
    assert key.status_code == 201, key.text
    found.secret, found.key_id = key.json()["key"], key.json()["id"]
    return found


async def traffic(found: Team, count: int, model: str = "auto", secret: str = "") -> None:
    headers = {"Authorization": f"Bearer {secret or found.secret}"}
    body = {"model": model, "max_tokens": 50, "messages": [{"role": "user", "content": "made up"}]}
    gate = asyncio.Semaphore(8)

    async def one(n: int) -> None:
        body_n = {**body, "messages": [{"role": "user", "content": f"made up {n}"}]}
        async with gate:
            reply = await site.api.client.post(
                "/v1/chat/completions", json=body_n, headers=headers
            )
        assert reply.status_code == 200, reply.text

    await asyncio.gather(*(one(n) for n in range(count)))


class Tab:
    """A browser page that keeps every script error and server error it sees."""

    def __init__(self, page) -> None:
        self.page = page
        self.errors: list[str] = []
        page.on(
            "console",
            lambda m: self.errors.append(m.text)
            # The header's signed-out probe answers 401 by design.
            if m.type == "error" and not m.location.get("url", "").endswith("/auth/me")
            else None,
        )
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on(
            "response",
            lambda r: self.errors.append(f"{r.status} {r.url}") if r.status >= 500 else None,
        )

    async def go(self, path: str, status: int = 200) -> str:
        reply = await self.page.goto(f"{WEB}{path}", wait_until="networkidle")
        assert reply and reply.status == status, f"{path}: {reply and reply.status}"
        return await self.text()

    async def text(self) -> str:
        return await self.page.inner_text("body")

    async def see(self, words: str, timeout: float = 10) -> None:
        await self.page.get_by_text(words, exact=False).first.wait_for(timeout=timeout * 1000)

    async def button(self, name: str, within=None) -> None:
        await (within or self.page).get_by_role("button", name=name, exact=True).first.click()

    def dialog(self):
        return self.page.get_by_role("dialog")

    def clean(self) -> None:
        assert not self.errors, f"errors on {self.page.url}: {self.errors[:5]}"


@asynccontextmanager
async def tab(t, who: Person | None = None, **options):
    """A fresh browser profile; signed in through the real button if `who` is given."""
    await up(t)
    context = await site.browser.new_context(base_url=WEB, **options)
    context.set_default_timeout(90_000 if os.environ.get("SCREENS_DEV") == "1" else 10_000)
    # The header asks /auth/me and never reads the body, so Chromium keeps the request open
    # and "networkidle" never comes. Read it here; nothing a visitor sees changes.
    await context.add_init_script(
        "const real = window.fetch; window.fetch = async (...a) => { const r = await real(...a);"
        " if (a[0] === '/auth/me') r.clone().arrayBuffer().catch(() => {}); return r; };"
    )
    found = Tab(await context.new_page())
    try:
        if who:
            await context.add_cookies(
                [{"name": "who", "value": who.email, "url": t.standin.url}]
            )
            await found.page.goto(f"{WEB}/workspaces", wait_until="networkidle")
            await found.page.get_by_role("link", name="Continue with Google").click()
            await found.page.wait_for_load_state("networkidle")
            found.errors.clear()
        yield found
    except Exception:
        folder = os.environ.get("SCREENS_SHOTS")
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
            await found.page.screenshot(path=f"{folder}/{uuid.uuid4().hex[:8]}.png", full_page=True)
        raise
    finally:
        await context.close()


def as_json(value) -> str:
    return json.dumps(value)
