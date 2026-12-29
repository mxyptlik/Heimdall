"""Added latency, first byte, large bodies, listing under refresh. TL-204 to TL-207.

Run alone on a quiet machine. The stand-in and the load sender share this process.
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _perf import client, cpu_seconds, load, record, teams  # noqa: E402
from lib.harness import CHAT, Skip, Suite, run  # noqa: E402

suite = Suite()
COUNT = int(os.environ.get("SPEED_REQUESTS", "300"))
BASELINE = os.environ.get("SPEED_BASELINE", "")  # a PERF_OUT file from the previous release


@suite.case("TL-204", 600)
async def added_latency(t):
    plain = {"model": "auto", "max_tokens": 50, "messages": [{"role": "user", "content": "hi"}]}
    found = {}
    # "limits on" is a key with its own money and per-minute limits, too high to be hit.
    for name, env, connected, limited in (
        ("plain", {}, False, False),
        ("limits", {}, False, True),
        ("connections", {}, True, False),
        ("reader", {"HEIMDALL_TASK_READER": "made-up/decider-1",
                    "HEIMDALL_TASK_READER_USD_PER_MILLION": "0.1"}, False, False),
    ):  # fmt: skip
        server = await t.start(**env)
        (w,) = await teams(t, server, 1)
        t.standin.decide = lambda text: {}
        key = w.key
        if limited:
            key = (await w.new_key(limit_usd="100", requests_per_minute=100000))["key"]
        if connected:
            await w.connect("openai", {"openai/gpt-5": ("1", "2")})
        async with client(server) as http:
            await load(t, http, [key], plain, 1, total=20)
            one = await load(t, http, [key], plain, 1, total=COUNT)
            many = await load(t, http, [key], plain, 16, total=COUNT * 2)
        assert set(one.codes) == {"200"} and set(many.codes) == {"200"}, (one.codes, many.codes)
        record("TL-204", setup=name, p50_ms=one.p(0.5), p95_ms=one.p(0.95),
               p50_16=many.p(0.5), p95_16=many.p(0.95), per_s=many.rate)  # fmt: skip
        found[name] = one.p(0.5)
        await server.stop()
    if not BASELINE:
        print("  TL-204 note: no SPEED_BASELINE, so only recorded")
        return
    lines = [json.loads(x) for x in Path(BASELINE).read_text().splitlines()]
    slower = [
        f"{x['setup']}: {x['p50_ms']} -> {found[x['setup']]} ms"
        for x in lines
        if x["case"] == "TL-204" and found.get(x["setup"], 0) > x["p50_ms"] * 1.1
    ]
    assert not slower, "; ".join(slower)


@suite.case("TL-205", 300)
async def first_byte(t):
    server = await t.start(pool_file=True)
    (w,) = await teams(t, server, 1)
    headers = {"Authorization": f"Bearer {w.key}"}

    async def measure(http, url, **kwargs) -> list[float]:
        took = []
        for _ in range(100):
            began = time.perf_counter()
            async with http.stream("POST", url, json={**CHAT, "stream": True}, **kwargs) as reply:
                assert reply.status_code == 200, await reply.aread()
                first = True
                async for _part in reply.aiter_bytes():  # Read to the end, once.
                    if first:
                        took.append(time.perf_counter() - began)
                        first = False
        return sorted(took)

    async with client(server) as http:
        halves = []
        for round_ in (1, 2):
            through = await measure(http, "/v1/chat/completions", headers=headers)
            direct = await measure(http, f"{t.standin.url}/api/v1/chat/completions")
            added = round((through[50] - direct[50]) * 1000, 1)
            halves.append(added)
            record("TL-205", round=round_, added_p50_ms=added,
                   p95_ms=round(through[95] * 1000, 1))  # fmt: skip
    assert abs(halves[0] - halves[1]) <= max(10, halves[0] * 0.5), f"not stable: {halves}"


@suite.case("TL-206", 600)
async def large_bodies(t):
    server = await t.start(pool_file=True)
    (w,) = await teams(t, server, 1)

    def body(content) -> bytes:
        return json.dumps({"model": "auto", "max_tokens": 50, "messages": content}).encode()

    large = {
        "31 MB": body([{"role": "user", "content": "made up " * (31 * 1024**2 // 8)}]),
        "90,000 messages": body([{"role": "user", "content": "x"}] * 90_000),
        "over the part limit": body([{"role": "user", "content": "x"}] * 120_000),
        "over 32 MB": body([{"role": "user", "content": "y" * (33 * 1024**2)}]),
    }
    async with client(server) as http:
        for name, raw in large.items():
            small: list[float] = []
            done = False

            async def ping() -> None:
                while not done:
                    began = time.perf_counter()
                    await http.get("/healthz")
                    small.append(time.perf_counter() - began)
                    await asyncio.sleep(0.02)

            pinging = asyncio.create_task(ping())
            began = time.perf_counter()
            reply = await w.post("/v1/chat/completions", raw)
            whole = time.perf_counter() - began
            done = True
            await pinging
            worst = round(max(small) * 1000, 1)
            record("TL-206", body=repr(name), status=reply.status_code,
                   seconds=round(whole, 2), worst_small_ms=worst)  # fmt: skip
            assert reply.status_code < 500, f"{name}: {reply.status_code}"
            assert worst < 1000, f"{name}: a small request waited {worst} ms"


@suite.case("TL-207", 600)
async def listing_under_refresh(t):
    server = await t.start(HEIMDALL_OFFER_INTERVAL_S="60")
    (w,) = await teams(t, server, 1)
    models = {f"made-up-model-{n}": ("1", "2") for n in range(2000)}
    try:
        await w.connect("openai", models)
    except AssertionError as exc:
        raise Skip(f"could not store a large list: {exc}") from None
    async with client(server) as http:
        headers = {"Authorization": f"Bearer {w.key}"}
        first = (await http.get("/v1/models", headers=headers)).json()
        record("TL-207", listed=len(first["data"]))
        stalls: list[float] = []
        lists: list[float] = []
        end = time.monotonic() + 90  # long enough for one refresh to run

        async def watch(url, found, **kwargs) -> None:
            while time.monotonic() < end:
                began = time.perf_counter()
                reply = await http.get(url, **kwargs)
                assert reply.status_code == 200, reply.status_code
                found.append(time.perf_counter() - began)
                await asyncio.sleep(0.05)

        cpu = cpu_seconds(server.process.pid)
        await asyncio.gather(
            watch("/healthz", stalls),
            watch("/v1/models", lists, headers=headers),
            load(t, http, [w.key], {**CHAT, "model": "auto"}, 8, seconds=90),
        )
    used = (cpu_seconds(server.process.pid) - cpu) / 90
    worst = round(max(stalls) * 1000, 1)
    record("TL-207", worst_small_ms=worst, models_p95_ms=round(sorted(lists)[int(len(lists) * 0.95)]
           * 1000, 1), cpu_share=round(used, 2))  # fmt: skip
    assert worst < 1000, f"a stall of {worst} ms"


run(suite)
