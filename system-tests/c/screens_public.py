"""Public pages, guides, status, error pages and sign-in messages. TL-186 to TL-189, TL-263."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _web  # noqa: E402
from lib.harness import Suite, run  # noqa: E402

suite = Suite()
PAGES = ["/", "/product", "/models", "/setup", "/self-host", "/trust", "/support",
         "/changelog", "/legal/privacy", "/legal/terms"]  # fmt: skip


@suite.case("TL-186", 180)
async def public_pages(t):
    async with _web.tab(t) as tab:
        links, bad = set(), []
        for path in PAGES:
            await tab.go(path)
            for href in await tab.page.eval_on_selector_all(
                "a[href^='/']", "found => found.map(a => a.getAttribute('href'))"
            ):
                links.add(href.split("#")[0])
        for href in sorted(links - {""}):
            reply = await tab.page.request.get(href)
            if reply.status >= 400:
                bad.append(f"{href} {reply.status}")
        assert not bad, f"dead links: {bad}"
        tab.clean()
    print("  TL-186 note: compare what the pages claim with the server by reading them")


@suite.case("TL-187", 120)
async def docs_and_search(t):
    async with _web.tab(t, permissions=["clipboard-read", "clipboard-write"]) as tab:
        await tab.go("/docs")
        hrefs = await tab.page.eval_on_selector_all(
            "a[href^='/docs/']", "found => found.map(a => a.getAttribute('href'))"
        )
        assert hrefs, "no guides listed"
        for href in sorted({h.split("#")[0] for h in hrefs}):
            await tab.go(href)
            missing = await tab.page.evaluate(
                "() => [...document.querySelectorAll('a[href^=\"#\"]')]"
                ".map(a => a.getAttribute('href').slice(1))"
                ".filter(id => id && !document.getElementById(decodeURIComponent(id)))"
            )
            assert not missing, f"{href} anchors lead nowhere: {missing}"
        await tab.go("/docs")
        await tab.page.get_by_label("Search the documentation").fill("idempotency")
        await tab.see("idempot")
        await tab.page.get_by_label("Search the documentation").fill("zzzz-nothing")
        await tab.see("No page matches")
        await tab.go("/docs/guides/quickstart-python")
        await tab.page.get_by_role("button", name="Copy python example").first.click()
        await tab.see("Copied")
        assert (await tab.page.evaluate("navigator.clipboard.readText()")).strip()
        tab.clean()


@suite.case("TL-188", 120)
async def status_page(t):
    async with _web.tab(t) as tab:
        assert "is answering" in await tab.go("/status")
        await _web.site.api.stop()
        try:
            assert "is not answering" in await tab.go("/status")
        finally:
            _web.site.api = await _web.start_api(t)
        assert "is not answering" not in await tab.go("/status")


@suite.case("TL-189", 120)
async def error_pages(t):
    found = await _web.team(t)
    async with _web.tab(t, found.owner) as tab:
        text = await tab.go("/no-such-page-made-up", status=404)
        assert "Traceback" not in text
        await _web.site.api.stop()
        try:
            await tab.page.goto(f"{_web.WEB}{found.path}", wait_until="networkidle")
            text = await tab.text()
            assert "wrong" in text.lower() or "not answering" in text.lower(), text[:300]
            for trace in ("Traceback", "ECONNREFUSED", "node_modules", "at async"):
                assert trace not in text, f"{trace} shown to the visitor"
        finally:
            _web.site.api = await _web.start_api(t)


@suite.case("TL-263", 90)
async def sign_in_messages(t):
    said = {
        "SIGN_OUT_FAILED": "You are still signed in",
        "SIGN_IN_UNAVAILABLE": "Google sign-in is not answering",
        "SIGNED_UP_RECENTLY": "last 30 days",
        "TOO_MANY_SIGN_UPS": "Many people signed up today",
        "NOT_INVITED": "has no invitation",
        "MADE_UP_CODE": "Sign-in was not completed",
    }
    async with _web.tab(t) as tab:
        for code, words in said.items():
            assert words in await tab.go(f"/workspaces?problem={code}"), code
        # A real refusal: someone nobody invited presses the button.
        await tab.page.context.add_cookies(
            [{"name": "who", "value": "stranger-made-up@gmail.com", "url": t.standin.url}]
        )
        await tab.go("/workspaces")
        await tab.page.get_by_role("link", name="Continue with Google").click()
        await tab.see("has no invitation")


run(suite)
