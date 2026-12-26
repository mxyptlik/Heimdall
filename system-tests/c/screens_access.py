"""Themes, narrow screens, keyboard, double clicks, hostile names, select all, web headers.
TL-201 to TL-203, TL-215 (website half), TL-262."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _web  # noqa: E402
from lib.harness import Suite, run  # noqa: E402

suite = Suite()
SCREENS = ["", "/keys", "/connections", "/models", "/people", "/logs", "/usage",
           "/connect", "/settings"]  # fmt: skip
UNNAMED = """() => [...document.querySelectorAll('button,a[href],input,select,textarea')]
  .filter(e => e.type !== 'hidden' && e.offsetParent !== null)
  .filter(e => !(e.innerText || '').trim() && !e.getAttribute('aria-label')
    && !e.getAttribute('aria-labelledby') && !(e.labels && e.labels.length) && !e.title
    && !e.querySelector('img[alt]:not([alt=""]),svg title'))
  .map(e => e.outerHTML.slice(0, 120))"""
WIDE = "() => document.documentElement.scrollWidth - window.innerWidth"


@suite.case("TL-201", 240)
async def themes_narrow_keyboard(t):
    found = await _web.team(t)
    await _web.traffic(found, 3)
    paths = ["/", "/models", "/docs", "/trust", *[found.path + p for p in SCREENS]]
    problems = []
    for scheme in ("light", "dark"):
        async with _web.tab(
            t, found.owner, color_scheme=scheme, reduced_motion="reduce",
            viewport={"width": 320, "height": 700},
        ) as tab:  # fmt: skip
            for path in paths:
                await tab.go(path)
                wide = await tab.page.evaluate(WIDE)
                if wide > 1:
                    problems.append(f"{scheme} {path}: {wide}px sideways scroll")
                problems += [f"{path} unnamed: {e}" for e in await tab.page.evaluate(UNNAMED)]
                seen = set()
                for _ in range(12):
                    await tab.page.keyboard.press("Tab")
                    seen.add(await tab.page.evaluate(
                        "() => { const e = document.activeElement;"
                        " return e && e !== document.body ? e.outerHTML.slice(0, 80) : '' }"
                    ))  # fmt: skip
                if len(seen - {""}) < 2:
                    problems.append(f"{path}: Tab does not move the focus")
            tab.clean()
    async with _web.tab(t, found.owner) as tab:
        await tab.go(f"{found.path}/keys")
        await tab.page.get_by_role("button", name="Create key").focus()
        await tab.page.keyboard.press("Enter")
        await tab.dialog().wait_for()
        await tab.page.keyboard.press("Escape")
        await tab.dialog().wait_for(state="hidden")
        inside = await tab.page.evaluate("() => document.activeElement.textContent")
        if "Create key" not in (inside or ""):
            problems.append("focus is lost after closing the dialog")
    assert not problems, "; ".join(sorted(set(problems))[:8])
    print("  TL-201 note: colour contrast and screen reader wording need a person")


@suite.case("TL-202", 150)
async def double_click_and_lost_answer(t):
    found = await _web.team(t)
    async with _web.tab(t, found.owner) as tab:
        await tab.go(f"{found.path}/keys")

        async def slow(route):
            if route.request.method == "POST":
                await asyncio.sleep(1.5)
            await route.continue_()

        await tab.page.route("**/*", slow)
        await tab.button("Create key")
        await tab.dialog().get_by_label("Name").fill("Made-up once")
        await tab.dialog().locator("button[type=submit]").dblclick()
        await tab.dialog().get_by_label("New API key").wait_for()
        await tab.page.unroute("**/*")
        keys = (await found.owner.client.get(f"{found.api}/keys")).json()["keys"]
        assert len([k for k in keys if k["name"] == "Made-up once"]) == 1
        await tab.go(f"{found.path}/models")

        async def lost(route):
            if route.request.method == "POST":
                await route.fetch()  # the server does it, the answer never arrives
                await route.abort()
            else:
                await route.continue_()

        await tab.page.route("**/*", lost)
        await tab.page.get_by_label("Keep my data out of training").check()
        await tab.button("Save changes")
        await tab.see("No answer came back")


@suite.case("TL-203", 240)
async def hostile_names(t):
    nasty = "<img src=x onerror=window.hacked=1> \"'&{{7*7}} " + "W" * 55
    found = await _web.team(t, name=nasty[:100])
    await found.owner.client.post(f"{found.api}/keys", json={"name": nasty[:100]})
    made = await found.owner.client.post(
        f"{found.api}/connections",
        json={"provider": "openai", "api_key": "made-up-key-000001", "label": nasty[:80]},
    )
    assert made.status_code == 201, made.text
    await _web.traffic(found, 1)
    async with _web.tab(t, found.owner, viewport={"width": 360, "height": 800}) as tab:
        problems = []
        for path in SCREENS:
            await tab.go(found.path + path)
            assert not await tab.page.evaluate("window.hacked || 0"), f"{path} ran the name"
            assert not await tab.page.locator("main img[src=x]").count(), f"{path} made an image"
            wide = await tab.page.evaluate(WIDE)
            if wide > 1:
                problems.append(f"{path or '/'} {wide}px wider than the screen")
        await tab.go(f"{found.path}/people")
        await tab.button("Invite someone")
        await tab.dialog().get_by_label("Their Google email").fill("made-up-guest@gmail.com")
        await tab.button("Send invitation", tab.dialog())
        await tab.see("made-up-guest@gmail.com")
        tab.clean()
    mail = t.post.sent[-1][1]
    assert "<img" not in mail or "text/html" not in mail, "the mail carries live HTML"
    assert not problems, "; ".join(problems)


@suite.case("TL-215", 90)
async def web_headers_and_cookie(t):
    found = await _web.team(t)
    async with _web.tab(t, found.owner) as tab:
        for path in ("/", "/docs", "/workspaces", found.path, "/brand/none-made-up"):
            headers = (await tab.page.request.get(path)).headers
            assert headers.get("x-content-type-options") == "nosniff", path
            assert headers.get("x-frame-options") == "DENY", path
            assert "frame-ancestors 'none'" in headers.get("content-security-policy", ""), path
        cookies = await tab.page.context.cookies(_web.WEB)
        login = [c for c in cookies if c["name"].endswith("heimdall")]
        assert login and login[0]["httpOnly"] and login[0]["sameSite"] == "Lax", cookies
        assert "heimdall" not in await tab.page.evaluate("document.cookie")
    print("  TL-215 note: the Secure flag needs https; security.py checks the API half")


@suite.case("TL-262", 180)
async def select_all_shown(t):
    found = await _web.team(t)
    async with _web.tab(t, found.owner) as tab:
        await tab.go(f"{found.path}/models")
        await tab.page.get_by_text("Only models I choose").click()
        button = tab.page.get_by_role("button", name="Select all shown").first
        await button.wait_for()
        ticks = tab.page.get_by_role("group", name="Model tree").first.get_by_role("checkbox")
        await ticks.first.wait_for()
        await button.click()
        await tab.page.wait_for_load_state("networkidle")
        await tab.page.wait_for_timeout(1500)
        states = await ticks.evaluate_all("all => all.map(c => c.checked)")
        assert states and all(states), f"{states.count(False)} of {len(states)} left unticked"
        await tab.go(f"{found.path}/models")
        await tab.page.get_by_text("Only models I choose").click()
        await ticks.first.wait_for()
        await tab.page.route("**/v1/catalog**", lambda route: route.abort())
        await button.click()
        await tab.page.wait_for_timeout(1500)
        states = await ticks.evaluate_all("all => all.map(c => c.checked)")
        if not all(states):
            alerts = await tab.page.get_by_role("alert").count()
            assert alerts, "a later page failed and nothing says so"
        else:
            print("  TL-262 note: nothing more was fetched, so no later page could fail")


run(suite)
