"""A connection with no money left still serves what costs nothing (the free-model live finding).

Done means:
- An offer whose every price is zero is used through a pay-as-you-go connection that is out of
  money, and is not warned about as unreachable.
- A priced offer is never used through it, also after the free call succeeds or is refused.
- A negative balance still allows free calls. The figures below are synthetic.
- Once it does answer 402 to a free call, free offers rest for a while, then are tried again.
- A rate limit and a used-up plan stop free offers too.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from heimdall_api.choosing import costs_nothing
from heimdall_api.connection_policy import ConnectionPolicy
from heimdall_api.connection_service import FREE_RETRY_S
from heimdall_api.gates import Rules
from heimdall_api.model_listing import servable
from heimdall_api.offer import Offer
from heimdall_api.plan_usage import PlanState, parse_openrouter_credits
from heimdall_api.sources import openrouter, vercel

from .test_integration_e2e import KEYS, MODEL, Client, offer, running_app
from .test_policy_serving import X, database_url, two_models

__all__ = ["database_url"]

CHAT = {"model": MODEL, "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}
NO_CREDIT = {"data": {"total_credits": 0, "total_usage": 0}}


OWES = {"data": {"total_credits": 10, "total_usage": 20}}


async def out_of_credit(world: Client, offers: list[Offer], credits: object = NO_CREDIT) -> None:
    made = await world.connect("openrouter", KEYS["openrouter"], offers=offers)
    await world.app.state.plan_usage.record(
        parse_openrouter_credits(
            credits, connection_id=made.id, observed_at=world.app.state.plan_usage._now()
        )
    )


async def send(world: Client) -> httpx.Response:
    return await world.client.post("/v1/chat/completions", json=CHAT)


@pytest.mark.parametrize(("usd", "status"), [("0", 200), ("1", 503)])
async def test_no_credit_stops_only_what_costs_money(
    database_url: str, tmp_path: Path, usd: str, status: int
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await out_of_credit(world, [offer("openrouter", usd_in=usd, usd_out=usd)])
        for _ in range(2):  # A free success must not clear the mark for priced offers.
            reply = await send(world)
            assert reply.status_code == status, reply.text
        assert len(world.upstream.requests) == (2 if status == 200 else 0)


@pytest.mark.parametrize("refusal", [402, 429])
async def test_a_refused_free_call_says_nothing_about_the_balance(
    database_url: str, tmp_path: Path, refusal: int
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await out_of_credit(world, [offer("openrouter", usd_in="0", usd_out="0")])
        world.upstream.respond = lambda _: httpx.Response(
            refusal, json={"error": {"message": "slow down"}}
        )
        assert (await send(world)).status_code >= 400
        assert len(world.upstream.requests) == 1
        stored = await world.pool.fetchrow(
            "SELECT state, source, windows::text AS windows FROM core.plan_usage"
        )
        assert stored is not None and stored["source"] == "openrouter-credits", dict(stored or {})


@pytest.mark.parametrize(("usd", "status"), [("0", 200), ("1", 503)])
async def test_a_negative_balance_stops_only_what_costs_money(
    database_url: str, tmp_path: Path, usd: str, status: int
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        offered = [offer("openrouter", model=X, maker="anthropic", usd_in=usd, usd_out=usd)]
        await out_of_credit(world, offered, OWES)
        for _ in range(2):
            reply = await world.client.post("/v1/chat/completions", json=CHAT | {"model": X})
            assert reply.status_code == status, reply.text
        service = world.app.state.connection_service
        found = await servable(service, world.workspace, Rules(), ConnectionPolicy(), at_once=True)
        assert found is not None and (X in found) is (status == 200)


async def test_a_402_on_a_free_call_rests_the_free_offers_for_a_while(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path) as world:
        await out_of_credit(world, [offer("openrouter", usd_in="0", usd_out="0")], OWES)
        answer = world.upstream.respond
        world.upstream.respond = lambda _: httpx.Response(
            402, json={"error": {"code": 402, "message": "Insufficient credits"}}
        )
        assert (await send(world)).status_code >= 400
        world.upstream.respond = answer
        assert (await send(world)).status_code >= 400
        assert len(world.upstream.requests) == 1
        service = world.app.state.connection_service
        now = service._now
        service._now = lambda: now() + timedelta(seconds=FREE_RETRY_S + 1)
        reply = await send(world)
        assert reply.status_code == 200, reply.text


async def test_a_rate_limit_stops_free_offers_too(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path) as world:
        made = await world.connect(
            "openrouter", KEYS["openrouter"], offers=[offer("openrouter", usd_in="0", usd_out="0")]
        )
        await world.plan(made.id, provider="openrouter", state=PlanState.LIMITED, remaining=None)
        assert (await send(world)).status_code != 200
        assert world.upstream.requests == []


async def test_a_used_up_plan_stops_a_free_offer(database_url: str, tmp_path: Path) -> None:
    async with running_app(database_url, tmp_path) as world:
        made = await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            offers=[offer("opencode-go", usd_in="0", usd_out="0")],
        )
        await world.plan(made.id, state=PlanState.EXHAUSTED, remaining=Decimal(0))
        assert (await send(world)).status_code != 200
        assert world.upstream.requests == []


@pytest.mark.parametrize(("usd", "listed"), [("0", True), ("1", False)])
async def test_a_free_model_behind_an_empty_balance_can_be_served_now(
    database_url: str, tmp_path: Path, usd: str, listed: bool
) -> None:
    """What the backup warning asks."""
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        offered = [offer("openrouter", model=X, maker="anthropic", usd_in=usd, usd_out=usd)]
        await out_of_credit(world, offered)
        service = world.app.state.connection_service
        found = await servable(service, world.workspace, Rules(), ConnectionPolicy(), at_once=True)
        assert found is not None and (X in found) is listed


@pytest.mark.parametrize(
    "unknown",
    [
        {"request": "-1"},
        {"new_fee": "0.01"},
        {"overrides": [{"min_context": 1000, "prompt": "0.001"}]},
        {"overrides": [{"min_prompt_tokens": -1, "prompt": "0.001"}]},
        {"request": "0.01"},
    ],
)
def test_a_price_that_is_not_understood_is_never_free(unknown: dict[str, object]) -> None:
    free = {"prompt": "0", "completion": "0"}
    for pricing, costs in ((free, True), (free | unknown, False)):
        entry = {"id": "a/b", "name": "b", "pricing": pricing}
        (read,) = openrouter.read_models({"data": [entry]}, datetime.now(UTC)).offers
        assert costs_nothing(read) is costs, pricing


@pytest.mark.parametrize(
    "unknown",
    [{"web_search": "-1"}, {"new_fee": "1"}, {"speech_input_character_cost": "0.001"}],
)
def test_a_vercel_price_that_is_not_understood_is_never_free(unknown: dict[str, str]) -> None:
    pricing = {"input": "0", "output": "0"} | unknown
    entry = {"id": "a/b", "name": "b", "type": "language", "pricing": pricing}
    (read,) = vercel.read_models({"data": [entry]}, datetime.now(UTC)).offers
    assert not costs_nothing(read), read.not_understood


async def test_free_cooldown_does_not_poison_model_listing(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await out_of_credit(
            world, [offer("openrouter", model=X, maker="anthropic", usd_in="0", usd_out="0")]
        )
        service = world.app.state.connection_service
        world.upstream.respond = lambda _: httpx.Response(
            402, json={"error": {"code": 402, "message": "Insufficient credits"}}
        )

        async def ask() -> int:
            return (
                await world.client.post("/v1/chat/completions", json=CHAT | {"model": X})
            ).status_code

        async def listed() -> bool:
            return X in {m["id"] for m in (await world.client.get("/v1/models")).json()["data"]}

        assert await ask() >= 400
        during = await listed()
        assert X not in (
            await servable(service, world.workspace, Rules(), ConnectionPolicy(), at_once=True)
            or set()
        )
        world.upstream.respond = None
        assert await ask() >= 400
        assert len(world.upstream.requests) == 1
        now = service._now
        service._now = lambda: now() + timedelta(seconds=FREE_RETRY_S + 1)
        assert await ask() == 200
        assert await listed()
        assert during
        assert X in (
            await servable(service, world.workspace, Rules(), ConnectionPolicy(), at_once=True)
            or set()
        )
