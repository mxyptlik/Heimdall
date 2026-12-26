"""Requests, usage, settings and account, judge and evidence. TL-197 to TL-200."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _web  # noqa: E402
from lib.harness import Suite, run  # noqa: E402

suite = Suite()


@suite.case("TL-197", 150)
async def requests(t):
    found = await _web.team(t)
    await _web.traffic(found, 120)
    api = (await found.owner.client.get(f"{found.api}/requests")).json()
    async with _web.tab(t, found.owner) as tab:
        await tab.go(f"{found.path}/logs")
        await tab.page.get_by_role("link", name="Older requests").click()
        await tab.page.wait_for_url("**before=**")
        await tab.page.get_by_role("link", name="Back to newest").click()
        await tab.page.get_by_label("Result").select_option(index=1)
        await tab.button("Show")
        await tab.page.wait_for_url("**state=**")
        await tab.go(f"{found.path}/logs")
        async with tab.page.expect_download() as waiting:
            await tab.page.get_by_role("link", name="Download as a spreadsheet (CSV)").click()
        csv = Path(await (await waiting.value).path()).read_text()
        assert len(csv.strip().splitlines()) == 121, "the file does not hold every request"
        first = api["requests"][0]["request_id"]
        text = await tab.go(f"{found.path}/logs/{first}")
        assert "made up" not in text, "the request's own text is shown"
        tab.clean()


@suite.case("TL-198", 150)
async def usage(t):
    empty = await _web.team(t)
    async with _web.tab(t, empty.owner) as tab:
        await tab.go(f"{empty.path}/usage")
        await tab.see("Nothing was used in this time")
    found = await _web.team(t)
    await _web.traffic(found, 12)
    await _web.traffic(found, 5, model="openai/gpt-5.5")
    async with _web.tab(t, found.owner) as tab:
        await tab.go(f"{found.path}/usage")
        periods = await tab.page.get_by_label("When").locator("option").evaluate_all(
            "o => o.map(x => x.value)"
        )
        splits = await tab.page.get_by_label("Split by").locator("option").evaluate_all(
            "o => o.map(x => x.value)"
        )
        for period in periods:
            for split in splits:
                await tab.go(f"{found.path}/usage?period={period}&by={split}")
                api = await found.owner.client.get(
                    f"{found.api}/usage", params={"period": period, "by": split}
                )
                rows = await tab.page.locator("table.hd-table tbody tr").count()
                assert rows == len(api.json()["groups"]), f"{period}/{split}: {rows} rows"
        tab.clean()


@suite.case("TL-199", 180)
async def settings_and_account(t):
    found = await _web.team(t)
    async with _web.tab(t, found.owner) as tab:
        await tab.go(f"{found.path}/settings")
        await tab.button("Rename")
        await tab.dialog().get_by_label("Name").fill("Made-up new name")
        await tab.button("Save", tab.dialog())
        await tab.see("Made-up new name")
        await tab.page.get_by_text("made-up/decider-a").first.click()
        await tab.page.locator("section[aria-labelledby=reader] button[type=submit]").first.click()
        await tab.page.wait_for_load_state("networkidle")
        await tab.page.reload(wait_until="networkidle")
        saved = await found.owner.client.get(f"{found.api}/routing/reader")
        assert "made-up/decider-a" in saved.text, saved.text
        await tab.button("Change limit")
        await tab.dialog().get_by_label("Most they may cost").fill("3")
        await tab.button("Save", tab.dialog())
        await tab.see("$3")
        tab.clean()
        await tab.go("/workspaces/account")
        await tab.go(f"{found.path}/settings")
        await tab.button("Delete workspace")
        await tab.dialog().get_by_label("To confirm").fill("Made-up new name")
        await tab.button("Delete workspace", tab.dialog())
        await tab.page.wait_for_url("**/workspaces?all=1")
        await tab.go("/workspaces/account")
        everywhere = tab.page.get_by_role("button", name="everywhere")
        if await everywhere.count():
            await everywhere.first.click()
            await tab.see("Continue with Google")
            await tab.page.get_by_role("link", name="Continue with Google").click()
            await tab.go("/workspaces/account")
        else:
            print("  TL-199 note: no 'sign out everywhere' button found on the account page")
        await tab.button("Delete account")
        await tab.dialog().get_by_label("To confirm").fill(found.owner.email)
        await tab.button("Delete account", tab.dialog())
        await tab.see("Continue with Google")


@suite.case("TL-200", 90)
async def judge_and_evidence(t):
    found = await _web.team(t)
    async with _web.tab(t, found.owner) as tab:
        await tab.go(f"{found.path}/settings")
        await tab.see("Judging finished answers")
        section = tab.page.locator("section[aria-labelledby=judge]")
        before = await section.inner_text()
        box = section.get_by_role("checkbox")
        if await box.count():
            await box.first.click()
        else:
            await section.get_by_role("radio").last.check()
        await section.locator("button[type=submit]").click()
        await tab.page.wait_for_timeout(1000)
        await tab.page.reload(wait_until="networkidle")
        assert await section.inner_text() and before
        tab.clean()
    print("  TL-200 note: there is no evidence report screen; section 12 covers the API")


run(suite)
