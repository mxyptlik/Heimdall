"""The parts of TL-191, 192, 193, 195, 199, 201 and 261 that the other screen files leave out."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _web  # noqa: E402
from lib.harness import Suite, run  # noqa: E402

suite = Suite()
GPT = "openai/gpt-5"
OWN = "Spending on your own provider keys"


async def restart_api(t, **env):
    if _web.site.api is not None:
        await _web.site.api.stop()
    _web.site.api = await _web.start_api(t, **env)


async def connect(found, provider, label, **more):
    made = await found.owner.client.post(
        f"{found.api}/connections",
        json={"provider": provider, "api_key": "made-up-key-" + label.replace(" ", "-") + "-0001", "label": label, **more},
    )
    assert made.status_code == 201, made.text
    return made.json()


async def listed(found, what="connections"):
    return (await found.owner.client.get(f"{found.api}/{what}")).json()[what]


async def pick_model(box):
    await box.get_by_label("Search models").fill("gpt-5-nano")
    rows = box.get_by_role("list", name="Models")
    await rows.get_by_text("openai/gpt-5-nano", exact=True).wait_for()
    await rows.get_by_role("checkbox").first.check()


@suite.case("TL-191", 150)
async def own_key_spending_on_and_off(t):
    await _web.up(t)
    for setting in ("on", "off"):
        await restart_api(t, HEIMDALL_OWN_KEY_SPEND=setting)
        found = await _web.team(t)
        async with _web.tab(t, found.owner) as tab:
            new = await tab.go(found.path)
            assert "Get started" in new and "Create an API key" in new, new[:500]
            assert (OWN in new) == (setting == "on"), f"own-key {setting}: {new[:800]}"
            await _web.traffic(found, 1)
            used = await tab.go(found.path)
            assert "Get started" not in used and "Latest requests" in used, used[:500]
            tab.clean()


@suite.case("TL-192", 90)
async def copy_the_snippet(t):
    found = await _web.team(t)
    async with _web.tab(t, found.owner) as tab:
        await tab.page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        await tab.go(f"{found.path}/connect")
        shown = await tab.page.locator("pre.hd-code").first.inner_text()
        await tab.page.get_by_role("button", name="Copy").first.click()
        await tab.see("Copied")
        got = await tab.page.evaluate("() => navigator.clipboard.readText()")
        assert got.strip() == shown.strip(), f"copied {got[:200]!r}, shown {shown[:200]!r}"
        tab.clean()


@suite.case("TL-193", 180)
async def key_dialogs(t):
    found = await _web.team(t)
    await connect(found, "openrouter", "Made-up router")
    async with _web.tab(t, found.owner) as tab:
        page = tab.page
        await tab.go(f"{found.path}/keys")
        await tab.button("Create key")
        box = tab.dialog()
        await box.get_by_label("Name").fill("Made-up limited")
        await box.get_by_role("radio", name="$20", exact=True).check()
        await box.get_by_label("How often the limit starts again").select_option("week")
        await box.get_by_label("Stops working after").select_option("30")
        await box.get_by_text("More limits").click()
        await box.get_by_role("radio", name="10", exact=True).check()
        await box.get_by_role("radio", name="Only models I choose").check()
        await pick_model(box)
        await box.get_by_role("radio", name="Only connections I choose").check()
        await box.get_by_role("checkbox", name="OpenRouter").first.check()
        await box.get_by_role("button", name="Create key", exact=True).click()
        await box.get_by_label("New API key").wait_for()
        await tab.button("I have saved it", box)
        keys = await listed(found, "keys")
        (key,) = [k for k in keys if k["name"] == "Made-up limited"]
        assert float(key["limit"]) == 20 and key["limit_period"] == "week", key
        assert key["requests_per_minute"] == 10 and key["expires_at"], key
        assert len(key["models"]) == 1 and key["connection_targets"], key
        await tab.go(f"{found.path}/keys/{key['id']}")
        await tab.button("Edit")
        box = tab.dialog()
        assert await box.get_by_role("radio", name="$20", exact=True).is_checked()
        assert await box.get_by_role("radio", name="Only models I choose").is_checked()
        assert await box.get_by_role("radio", name="Only connections I choose").is_checked()
        await box.get_by_label("Stops working after").select_option("")
        await tab.button("Save", box)
        await tab.see("Saved.")
        await page.reload(wait_until="networkidle")
        (key,) = [k for k in await listed(found, "keys") if k["name"] == "Made-up limited"]
        assert key["expires_at"] is None and key["connection_targets"], key
        await tab.button("Delete")
        await tab.button("Delete key", tab.dialog())
        await tab.dialog().wait_for(state="hidden")
        await page.wait_for_load_state("networkidle")
        left = [k for k in await listed(found, "keys") if k["name"] == "Made-up limited"]
        assert not left or left[0]["status"] != "active", left
        tab.clean()


@suite.case("TL-195", 240)
async def connection_controls(t):
    found = await _web.team(t)
    await t.offers("opencode-go", {GPT: ("1", "2")})
    await t.offers("openrouter", {GPT: ("1", "2")})
    async with _web.tab(t, found.owner) as tab:
        page = tab.page
        await tab.go(f"{found.path}/connections")
        rows = page.get_by_role("list", name="Connections").locator(":scope > li")
        # Add a pay-as-you-go account with auto-switch off.
        await tab.button("Connect an account")
        box = tab.dialog()
        await box.get_by_label("Provider").select_option("openrouter")
        warning = "you pay for what it uses"
        assert warning in await box.inner_text(), "no warning about paying"
        await box.get_by_label("Carry on with this account").uncheck()
        await box.get_by_label("Name (optional)").fill("Made-up paid")
        await box.get_by_label("API key").fill("made-up-key-paid-000000001")
        await box.locator("button[type=submit]").click()
        await box.wait_for(state="hidden")
        await tab.see("Auto-switch: Off")
        await tab.button("Auto-switch")
        await tab.dialog().get_by_label("Carry on with this account").check()
        await tab.button("Save", tab.dialog())
        await tab.see("Auto-switch: On")
        await tab.button("Turn off")
        await tab.see("Disabled")
        await tab.button("Turn on")
        await tab.see("Enabled")
        await connect(found, "opencode-go", "Made-up plan")
        await page.reload(wait_until="networkidle")
        await tab.see("Plan usage: unknown")
        await tab.see("Renews: unknown")
        first = (await listed(found))[0]["label"]
        await page.get_by_role("button", name=f"Move {first} down").click()
        await page.wait_for_load_state("networkidle")
        for _ in range(100):
            if (await listed(found))[0]["label"] != first:
                break
            await page.wait_for_timeout(100)
        assert (await listed(found))[0]["label"] != first, "the order was not saved"
        await page.reload(wait_until="networkidle")
        assert first in await rows.nth(1).inner_text(), "the new order is not shown"
        # Turn one model off and on again.
        await page.get_by_role("button", name="Models on Made-up paid").click()
        await pick_model(tab.dialog())
        await tab.see("1 turned off")
        await tab.button("Done", tab.dialog())
        await tab.see("Turned off:")
        await page.reload(wait_until="networkidle")
        await tab.see("Turned off:")
        # The plan runs out, and the paid account is refused one model.
        def refuse(r):
            if r["method"] != "POST":
                return None
            if "made-up-key-Made-up-plan" in str(r["headers"]):
                return 429, {"error": {"code": "usage_limit_reached",
                                       "message": "usage limit reached"}}, {}  # fmt: skip
            return 404, {"error": {"code": "model_not_found", "message": "model not found"}}, {}

        t.standin.refuse = refuse
        reply = await _web.site.api.client.post(
            "/v1/chat/completions",
            json={"model": GPT, "messages": [{"role": "user", "content": "made up"}]},
            headers={"Authorization": f"Bearer {found.secret}"},
        )
        assert reply.status_code >= 400, reply.text
        t.standin.refuse = None
        await page.reload(wait_until="networkidle")
        text = await tab.text()
        missing = [w for w in ("Ran out", "Not offered:", "try it again after") if w not in text]
        assert "made-up-key-" not in await page.content(), "a provider key is on the page"
        assert not missing, f"not shown: {missing}: {text[-1500:]}"
        await rows.filter(has_text="Made-up paid").get_by_role("button", name="Delete").click()
        await tab.button("Delete connection", tab.dialog())
        await tab.dialog().wait_for(state="hidden")
        await page.wait_for_load_state("networkidle")
        assert [c["label"] for c in await listed(found)] == ["Made-up plan"]
        tab.errors = [e for e in tab.errors if "503" not in e]
        tab.clean()


@suite.case("TL-199", 150)
async def own_key_limit_hidden_when_off(t):
    await _web.up(t)
    await restart_api(t, HEIMDALL_OWN_KEY_SPEND="off")
    try:
        found = await _web.team(t)
        async with _web.tab(t, found.owner) as tab:
            text = await tab.go(f"{found.path}/settings")
            assert "Your own provider keys" not in text, "shown with own-key spending off"
            assert await tab.page.get_by_role("button", name="Change limit").count() == 0
            tab.clean()
    finally:
        await restart_api(t)


# WCAG 2 contrast of every visible run of text against the colour painted behind it. Text over
# a picture or a gradient is left out.
CONTRAST = """() => {
  const ctx = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  const paint = (colours) => { ctx.clearRect(0, 0, 1, 1);
    for (const c of colours) { ctx.fillStyle = c; ctx.fillRect(0, 0, 1, 1); }
    return ctx.getImageData(0, 0, 1, 1).data; };
  const light = (p) => [0, 1, 2].map(i => p[i] / 255)
    .map(v => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
    .reduce((a, v, i) => a + v * [0.2126, 0.7152, 0.0722][i], 0);
  const bad = []; let seen = 0;
  for (const e of document.querySelectorAll('body *')) {
    if (![...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    if (!e.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
    if (e.closest('[aria-hidden=true],:disabled,canvas,svg,option')) continue;
    const box = e.getBoundingClientRect();
    if (box.width < 3 || box.height < 3) continue;
    const behind = []; let picture = false;
    for (let a = e; a; a = a.parentElement) {
      const s = getComputedStyle(a);
      if (s.backgroundImage !== 'none') picture = true;
      behind.unshift(s.backgroundColor);
    }
    if (picture) continue;
    seen++;
    const s = getComputedStyle(e);
    const base = getComputedStyle(document.documentElement).colorScheme.includes('dark')
      ? '#000' : '#fff';
    const bg = paint([base, ...behind]); const back = light(bg);
    const fg = light(paint([base, ...behind, s.color]));
    const ratio = (Math.max(fg, back) + 0.05) / (Math.min(fg, back) + 0.05);
    const size = parseFloat(s.fontSize);
    const least = size >= 24 || (size >= 18.66 && +s.fontWeight >= 700) ? 3 : 4.5;
    if (ratio < least - 0.05)
      bad.push(`${ratio.toFixed(2)} "${e.textContent.trim().slice(0, 30)}" ${e.tagName}.${e.className}`);
  }
  return {bad, seen};
}"""
# What a screen reader is told about the page as a whole.
TOLD = """() => {
  const bad = [];
  if (!document.documentElement.lang) bad.push('no page language');
  const h1 = [...document.querySelectorAll('h1')].filter(e => e.checkVisibility()).length;
  if (h1 !== 1) bad.push(`${h1} top headings`);
  if (document.querySelectorAll('main,[role=main]').length !== 1) bad.push('no single main part');
  for (const i of document.querySelectorAll('img:not([alt])')) bad.push('image with no alt');
  for (const d of document.querySelectorAll('dialog[open],[role=dialog]'))
    if (!d.getAttribute('aria-label') && !d.getAttribute('aria-labelledby')) bad.push('dialog unnamed');
  if (!document.title) bad.push('no title');
  return bad;
}"""


@suite.case("TL-201", 240)
async def contrast_and_screen_reader(t):
    found = await _web.team(t)
    await _web.traffic(found, 3)
    paths = ["/", "/models", "/docs", "/trust"] + [
        found.path + p
        for p in ("", "/keys", "/connections", "/models", "/people", "/logs", "/usage",
                  "/connect", "/settings")  # fmt: skip
    ]
    problems = []
    for scheme in ("light", "dark"):
        async with _web.tab(t, found.owner, color_scheme=scheme, reduced_motion="reduce") as tab:
            for path in paths:
                await tab.go(path)
                got = await tab.page.evaluate(CONTRAST)
                low = got["bad"]
                print(f"# TL-201 {scheme} {path}: {got['seen']} texts measured", file=sys.stderr)
                assert got["seen"] >= 5, f"{scheme} {path}: only {got['seen']} texts measured"
                problems += [f"{scheme} {path}: contrast {x}" for x in low[:3]]
                problems += [f"{path}: {x}" for x in await tab.page.evaluate(TOLD)]
    for one in sorted(set(problems)):
        print(f"# TL-201 {one}", file=sys.stderr)
    assert not problems, f"{len(set(problems))} problems: " + "; ".join(sorted(set(problems))[:5])


@suite.case("TL-261", 90)
async def site_address(t):
    """The build and the server both use non-default values here: see _web.py."""
    await _web.up(t)
    async with _web.httpx.AsyncClient(base_url=_web.WEB) as web:
        sitemap = (await web.get("/sitemap.xml")).text
        robots = (await web.get("/robots.txt")).text
        home = (await web.get("/")).text
    assert f"<loc>{_web.WEB}/trust</loc>" in sitemap, sitemap[:300]
    assert "localhost:3000" not in sitemap + robots + home, "the default address is still there"
    assert f"{_web.WEB}/sitemap.xml" in robots, robots
    assert f'content="{_web.WEB}' in home, "previews do not use the site address"


run(suite)
