"""Signed-in screens: workspaces, overview, connect, keys, models, connections, people.
TL-190 to TL-196."""

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _web  # noqa: E402
from lib.harness import Suite, run  # noqa: E402

suite = Suite()
ROLES = ("owner", "admin", "developer", "viewer")


@suite.case("TL-190", 90)
async def sign_in_and_list(t):
    one = await _web.team(t, name="Made-up first")
    two = await _web.team(t, name="Made-up second")
    async with _web.tab(t, one.owner) as tab:
        assert "Made-up second" not in await tab.go("/workspaces?all=1")
        await tab.see("Made-up first")
        await tab.go(two.path, status=200)
        await tab.see("not found")
        await tab.go(one.path)
        await tab.page.locator("summary[aria-label^='Account']").click()
        await tab.button("Sign out")
        await tab.see("Continue with Google")
        await tab.page.goto(f"{_web.WEB}{one.path}/keys", wait_until="networkidle")
        await tab.see("Continue with Google")
        await tab.see("Sign in to go back")


@suite.case("TL-191", 120)
async def overview(t):
    found = await _web.team(t, ROLES)
    async with _web.tab(t, found.owner) as tab:
        new = await tab.go(found.path)
        tab.clean()
    await _web.traffic(found, 3)
    usage = (await found.owner.client.get(found.api)).json()
    for role in ROLES:
        async with _web.tab(t, found.people[role]) as tab:
            text = await tab.go(found.path)
            tab.clean()
        assert text != new, f"{role}: the overview did not change after traffic"
        assert "$" in text, f"{role}: no spending shown"
    assert float(usage["spent"]) > 0


@suite.case("TL-192", 120)
async def connect_an_agent(t):
    found = await _web.team(t)

    async def snippets(address: str) -> None:
        async with _web.tab(t, found.owner) as tab:
            await tab.go(f"{found.path}/connect")
            choose = tab.page.get_by_label("What are you connecting?")
            options = await choose.locator("option").all_inner_texts()
            tools = options or await tab.page.get_by_role("radio").all()
            assert tools, "no agents offered"
            seen = set()
            for option in options:
                await choose.select_option(label=option)
                code = await tab.page.locator("pre.hd-code").first.inner_text()
                assert address in code, f"{option}: {address} missing from {code[:200]}"
                seen.add(code)
            assert not options or len(seen) > 1, "every agent got the same snippet"
            tab.clean()

    await _web.up(t)
    await snippets("")  # unset: any address, but a snippet for each agent
    await _web.stop_web()
    _web.site.web = _web.start_web(HEIMDALL_AGENT_URL="https://agents.example.test")
    await _web.wait_web()
    try:
        await snippets("agents.example.test")
    finally:
        await _web.stop_web()


@suite.case("TL-193", 150)
async def keys(t):
    found = await _web.team(t, ROLES)
    async with _web.tab(t, found.owner) as tab:
        await tab.go(f"{found.path}/keys")
        await tab.button("Create key")
        box = tab.dialog()
        await box.get_by_label("Name").fill("Made-up screen key")
        await box.get_by_role("button", name="Create key", exact=True).click()
        secret = (await box.get_by_label("New API key").inner_text()).strip()
        assert len(secret) > 20
        await tab.button("I have saved it", box)
        await tab.page.reload(wait_until="networkidle")
        assert secret not in await tab.page.content(), "the secret is shown again"
        await tab.page.get_by_role("link", name="Made-up screen key").first.click()
        await tab.see("Made-up screen key")
        await tab.button("Edit")
        await tab.dialog().get_by_label("Name").fill("Made-up renamed key")
        await tab.button("Save", tab.dialog())
        await tab.see("Saved.")
        await tab.page.reload(wait_until="networkidle")
        await tab.see("Made-up renamed key")
        await tab.button("Pause")
        await tab.see("Key paused")
        await tab.button("Replace")
        await tab.button("Make a new key", tab.dialog())
        second = (await tab.dialog().get_by_label("New API key").inner_text()).strip()
        assert second != secret
        await tab.button("I have saved it", tab.dialog())
        tab.clean()
    listed = (await found.owner.client.get(f"{found.api}/keys")).json()["keys"]
    assert [k for k in listed if k["name"] == "Made-up renamed key"]
    async with _web.tab(t, found.people["viewer"]) as tab:
        await tab.go(f"{found.path}/keys")
        assert await tab.page.get_by_role("button", name="Create key").count() == 0
    print("  TL-193 note: limits, models, connections and expiry fields, and revoke: listed in RUN.md as not automated")


@suite.case("TL-194", 120)
async def models_page(t):
    found = await _web.team(t, ("owner", "admin", "viewer"))
    async with _web.tab(t, found.owner) as first, _web.tab(t, found.people["admin"]) as second:
        await first.go(f"{found.path}/models")
        await second.go(f"{found.path}/models")
        train = first.page.get_by_label("Keep my data out of training")
        await train.check()
        await first.button("Save changes")
        await first.see("Saved.")
        await first.page.reload(wait_until="networkidle")
        assert await train.is_checked(), "the choice did not survive a reload"
        await second.button("Save changes")
        await second.see("Someone else has changed these settings")
        first.clean()
    async with _web.tab(t, found.people["viewer"]) as tab:
        await tab.go(f"{found.path}/models")
        button = tab.page.get_by_role("button", name="Save changes")
        assert await button.count() == 0 or await button.is_disabled(), "a viewer can save"


@suite.case("TL-195", 180)
async def connections(t):
    found = await _web.team(t)
    secrets = []
    async with _web.tab(t, found.owner) as tab:
        await tab.go(f"{found.path}/connections")
        await tab.see("No connections yet")
        providers = ["openai", "anthropic", "google-ai-studio", "openrouter", "vercel",
                     "opencode_go", "opencode_zen"]  # fmt: skip
        for number, provider in enumerate(providers):
            await tab.button("Connect an account")
            box = tab.dialog()
            choose = box.get_by_label("Provider")
            values = await choose.locator("option").evaluate_all("o => o.map(x => x.value)")
            wanted = provider if provider in values else provider.replace("_", "-")
            assert wanted in values, f"{provider} is not offered: {values}"
            await choose.select_option(wanted)
            await box.get_by_label("Name (optional)").fill(f"Made-up {number}")
            secrets.append(f"made-up-screen-key-{uuid.uuid4().hex}")
            await box.get_by_label("API key").fill(secrets[-1])
            await box.locator("button[type=submit]").click()
            await box.wait_for(state="hidden")
        await tab.page.reload(wait_until="networkidle")
        page = await tab.page.content()
        assert not [s for s in secrets if s in page], "a provider key is on the page"
        rows = tab.page.get_by_role("list", name="Connections").locator(":scope > li")
        assert await rows.count() == len(providers)
        await tab.page.get_by_role("button", name="Rename").first.click()
        await tab.dialog().get_by_label("Name").fill("Made-up renamed connection")
        await tab.button("Save", tab.dialog())
        await tab.see("Made-up renamed connection")
        tab.clean()
    print("  TL-195 note: auto switch, disable, reorder, models off, usage lines: listed in RUN.md as not automated")


@suite.case("TL-196", 150)
async def people(t):
    found = await _web.team(t, ROLES)
    developer = found.people["developer"]
    made = await developer.client.post(f"{found.api}/keys", json={"name": "Made-up dev key"})
    assert made.status_code == 201, made.text
    invited = f"invited-{uuid.uuid4().hex[:8]}@gmail.com"
    async with _web.tab(t, found.owner) as tab:
        await tab.go(f"{found.path}/people")
        await tab.button("Invite someone")
        await tab.dialog().get_by_label("Their Google email").fill(invited)
        await tab.button("Send invitation", tab.dialog())
        await tab.see(invited)
        assert any(to == invited for to, _ in t.post.sent), "no invitation mail"
        await tab.button("Take back")
        await tab.button("Take back", tab.dialog())
        await tab.see("Invitation cancelled")
        row = tab.page.locator("li, tr").filter(has_text=developer.email).last
        await tab.button("Remove", row)
        await tab.button("Remove", tab.dialog())
        await tab.see("Made-up dev key")
        tab.clean()
    async with _web.tab(t, found.people["viewer"]) as tab:
        await tab.go(f"{found.path}/people")
        assert await tab.page.get_by_role("button", name="Invite someone").count() == 0
        await tab.button("Leave")
        await tab.button("Leave", tab.dialog())
        await tab.page.get_by_role("heading", name="Your workspaces").wait_for()


run(suite)
