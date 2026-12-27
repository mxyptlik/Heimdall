"""Model pin/only policy, connection policy, key narrowing and receipts through the real app."""

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api import db
from heimdall_api.access import Key
from heimdall_api.connection_policy import ConnectionTarget
from heimdall_api.errors import ApiError
from heimdall_api.live import LiveRouter
from heimdall_api.preferences import Preferences, narrowed

from .conftest import new_database
from .test_connection_serving import asking
from .test_integration_e2e import (
    KEYS,
    offer,
    receipt_for,
    running_app,
)
from .test_offer_catalog import make_card

X = "anthropic/claude-opus-5.6"
Y = "openai/gpt-6.2-sol"
ZEN_KEY = "sk-opencode-zen-policy-test-0001"


@pytest.fixture
async def database_url() -> AsyncIterator[str]:
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await db.migrate(pool)
        finally:
            await pool.close()
        yield database.url


def custom_catalog(*cards: dict[str, Any]) -> Any:
    from datetime import UTC, datetime

    from heimdall_api.catalog import Catalog, make_model
    from heimdall_api.ranking import Ranker

    today = datetime.now(UTC).date()
    return Catalog(
        version="policy-test",
        cards=tuple(cards),
        models={card["model_id"]: make_model(card, today) for card in cards},
        ranker=Ranker([], {}),
        tasks={},
        replaced={},
        known=frozenset(card["model_id"] for card in cards),
    )


def two_models() -> Any:
    return custom_catalog(
        make_card(X, provider="anthropic", input_price=10, output_price=10),
        make_card(Y, provider="openai", input_price=1, output_price=1),
    )


def one_model() -> Any:
    return custom_catalog(make_card(X, provider="anthropic", input_price=10, output_price=10))


async def ask(
    world: Any,
    *,
    model: str = "auto",
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    reply: httpx.Response = await world.client.post(
        "/v1/chat/completions",
        json={
            "model": model,
            "max_tokens": 10,
            "messages": [{"role": "user", "content": "hi"}],
        },
        headers=headers or {},
    )
    return reply


async def save_prefs(world: Any, **values: Any) -> None:
    await world.app.state.preferences.save(world.workspace, Preferences(**values))


async def narrow_key(
    world: Any,
    *,
    models: list[str] | None = None,
    targets: list[dict[str, str]] | None = None,
) -> None:
    changes: list[str] = []
    args: list[Any] = [world.workspace]
    if models is not None:
        changes.append(f"models = ${len(args) + 1}")
        args.append(models)
    if targets is not None:
        changes.append(f"connection_targets = ${len(args) + 1}::jsonb")
        args.append(json.dumps(targets))
    await world.pool.execute(
        f"UPDATE core.api_keys SET {', '.join(changes)} WHERE workspace_id = $1", *args
    )


def attempts_models(world: Any, start: int) -> list[str]:
    return [body.get("model") for body in world.upstream.bodies[start:]]


def test_pinned_only_and_key_models_restrict_backups() -> None:
    catalog = two_models()
    router = LiveRouter(catalog)
    only = Preferences(models=frozenset({X, Y}))
    decision = router.decide(asking(), None, only)
    assert {decision.choice.model, *(item.model for item in decision.backups)} <= only.models
    pinned = Preferences(pinned_model=X)
    decision = router.decide(asking(), None, pinned)
    assert decision.choice.model == X
    assert decision.backups == ()
    key = Key(uuid.uuid4(), "w", models=frozenset({X}))
    narrowed_preferences = narrowed(only, key)
    decision = router.decide(asking(), None, narrowed_preferences)
    assert decision.choice.model == X
    assert all(item.model == X for item in decision.backups)
    with pytest.raises(ApiError) as caught:
        router.decide(replace(asking(), model=Y), None, pinned)
    assert (caught.value.status, caught.value.code) == (403, "MODEL_NOT_ALLOWED")


# --- Alias identity --------------------------------------------------------------------------


async def test_exact_alias_resolves_before_policy_and_is_recorded(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await world.connect(
            "openrouter",
            KEYS["openrouter"],
            label="OpenRouter",
            offers=[
                offer("openrouter", model=X, maker="anthropic"),
                offer("openrouter", model=Y, maker="openai"),
            ],
        )
        response = await ask(world, model="claude-opus-5.6")
        assert response.status_code == 200, response.text
        found, shown = await receipt_for(world, response)
        decision = found["decision"]
        assert decision["model"] == X
        assert decision["requested_model"] == "claude-opus-5.6"
        assert decision["resolved_model"] == X
        assert decision["alias_used"] == "claude-opus-5.6"
        assert decision["policy"]["requested_model"] == "claude-opus-5.6"
        assert decision["policy"]["resolved_model"] == X
        assert decision["policy"]["alias_used"] == "claude-opus-5.6"
        assert "alias" in decision["policy_why"].lower()
        assert KEYS["openrouter"] not in shown.text

        before = len(world.upstream.requests)
        for bogus in ("Claude", "CLAUDE-OPUS-5.6", "anthropic/claude-opus"):
            bad = await ask(world, model=bogus)
            assert (bad.status_code, bad.json()["error"]["code"]) == (404, "MODEL_NOT_FOUND")
        assert len(world.upstream.requests) == before

        await save_prefs(world, pinned_model=X)
        good = await ask(world, model="claude-opus-5.6")
        assert good.status_code == 200, good.text
        other = await ask(world, model="gpt-6.2-sol")
        assert (other.status_code, other.json()["error"]["code"]) == (403, "MODEL_NOT_ALLOWED")
        assert attempts_models(world, before) == [X]

        # Alias resolution also happens before a key's model narrowing.
        await save_prefs(world)
        await narrow_key(world, models=[X])
        allowed = await ask(world, model="claude-opus-5.6")
        assert allowed.status_code == 200, allowed.text
        narrowed_out = await ask(world, model="gpt-6.2-sol")
        assert (narrowed_out.status_code, narrowed_out.json()["error"]["code"]) == (
            403,
            "MODEL_NOT_ALLOWED",
        )


# --- Pinned / only / auto -------------------------------------------------------------------


async def test_pinned_model_uses_only_the_pin_and_never_backs_up(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await world.connect(
            "openrouter",
            KEYS["openrouter"],
            label="OpenRouter",
            offers=[
                offer("openrouter", model=X, maker="anthropic", usd_in="10", usd_out="10"),
                offer("openrouter", model=Y, maker="openai", usd_in="1", usd_out="1"),
            ],
        )
        plain = await ask(world)
        assert plain.status_code == 200, plain.text
        assert (await receipt_for(world, plain))[0]["decision"]["model"] == Y

        await save_prefs(world, pinned_model=X)
        pinned = await ask(world)
        assert pinned.status_code == 200, pinned.text
        found, _ = await receipt_for(world, pinned)
        decision = found["decision"]
        assert decision["model"] == X
        assert decision["policy"]["model_mode"] == "pinned"
        assert decision["policy"]["pinned_model"] == X
        assert "pinned" in decision["policy_why"].lower()
        listed = (await world.client.get("/v1/models")).json()["data"]
        named_ids = {item["id"] for item in listed if not item["id"].startswith("auto")}
        assert named_ids == {X}

        risky = await ask(
            world, headers={"Heimdall-Task": "change-codebase", "Heimdall-Risk": "high"}
        )
        assert risky.status_code == 200, risky.text
        assert (await receipt_for(world, risky))[0]["decision"]["model"] == X

        other = await ask(world, model=Y)
        assert (other.status_code, other.json()["error"]["code"]) == (403, "MODEL_NOT_ALLOWED")

        world.upstream.respond = lambda _: httpx.Response(429, json={"error": {"message": "busy"}})
        before = len(world.upstream.requests)
        failed = await ask(world)
        assert failed.status_code == 429, failed.text
        assert attempts_models(world, before) == [X]
        world.upstream.respond = None

        await save_prefs(world, pinned_model="anthropic/retired-model")
        before = len(world.upstream.requests)
        gone = await ask(world)
        assert (gone.status_code, gone.json()["error"]["code"]) == (404, "MODEL_NOT_FOUND")
        message = gone.json()["error"]["message"].lower()
        assert "pinned" in message and "no longer available" in message
        assert len(world.upstream.requests) == before
        blocked = await ask(world, model=Y)
        assert (blocked.status_code, blocked.json()["error"]["code"]) == (
            403,
            "MODEL_NOT_ALLOWED",
        )


# --- Connection policy ----------------------------------------------------------------------


async def test_prefer_tiers_group_rank_header_and_only_allowlist(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=one_model()) as world:
        ids = {}
        for provider, secret in (
            ("opencode-go", KEYS["opencode-go"]),
            ("opencode-zen", ZEN_KEY),
            ("openai", KEYS["openai"]),
        ):
            ids[provider] = (
                await world.connect(
                    provider,
                    secret,
                    label=provider,
                    offers=[offer(provider, model=X, maker="anthropic")],
                )
            ).id

        await save_prefs(
            world,
            connection_mode="prefer",
            connection_targets=(
                ConnectionTarget("provider", "openai"),
                ConnectionTarget("provider_group", "opencode"),
            ),
        )
        first = await ask(world)
        assert first.status_code == 200, first.text
        found, _ = await receipt_for(world, first)
        decision = found["decision"]
        assert found["attempts"][0]["connection_provider"] == "openai"
        policy = decision["policy"]
        assert policy["connection_mode"] == "prefer"
        assert policy["connection_targets"] == [
            {"kind": "provider", "id": "openai"},
            {"kind": "provider_group", "id": "opencode"},
        ]
        assert policy["matched_target"] == {"kind": "provider", "id": "openai"}
        assert (policy["matched_effect"], policy["matched_rank"]) == ("preferred", 1)

        await save_prefs(
            world,
            connection_mode="prefer",
            connection_targets=(
                ConnectionTarget("provider_group", "opencode"),
                ConnectionTarget("provider", "openai"),
            ),
        )
        grouped = await ask(world)
        assert grouped.status_code == 200, grouped.text
        found, _ = await receipt_for(world, grouped)
        assert found["attempts"][0]["connection_provider"] == "opencode-go"
        assert found["decision"]["policy"]["matched_target"] == {
            "kind": "provider_group",
            "id": "opencode",
        }
        assert found["decision"]["policy"]["matched_rank"] == 1

        # A named connection outside the prefer tier is allowed and wins.
        await save_prefs(
            world,
            connection_mode="prefer",
            connection_targets=(ConnectionTarget("provider", "openai"),),
        )
        named = await ask(world, headers={"Heimdall-Connection": str(ids["opencode-go"])})
        assert named.status_code == 200, named.text
        found, _ = await receipt_for(world, named)
        assert found["attempts"][0]["connection_provider"] == "opencode-go"
        assert found["attempts"][0]["connection_reason"] == "named_connection"
        assert found["decision"]["policy"]["matched_effect"] == "named"
        assert found["decision"]["policy"]["connection_provider"] == "opencode-go"

        # only is a hard allowlist, and a header outside it is refused with no fallback.
        await save_prefs(
            world,
            connection_mode="only",
            connection_targets=(ConnectionTarget("provider", "openai"),),
        )
        only = await ask(world)
        assert only.status_code == 200, only.text
        found, _ = await receipt_for(world, only)
        assert found["attempts"][0]["connection_provider"] == "openai"
        assert found["decision"]["policy"]["matched_effect"] == "only"
        before = len(world.upstream.requests)
        blocked = await ask(world, headers={"Heimdall-Connection": str(ids["opencode-go"])})
        assert (blocked.status_code, blocked.json()["error"]["code"]) == (
            403,
            "CONNECTION_NOT_ALLOWED",
        )
        assert len(world.upstream.requests) == before


async def test_key_connection_and_model_narrowing_at_runtime(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        ids = {}
        for provider, secret in (
            ("opencode-go", KEYS["opencode-go"]),
            ("openai", KEYS["openai"]),
        ):
            ids[provider] = (
                await world.connect(
                    provider,
                    secret,
                    label=provider,
                    offers=[offer(provider, model=X, maker="anthropic")],
                )
            ).id

        await narrow_key(world, targets=[{"kind": "provider", "id": "opencode-go"}])
        first = await ask(world)
        assert first.status_code == 200, first.text
        found, _ = await receipt_for(world, first)
        assert found["attempts"][0]["connection_provider"] == "opencode-go"
        policy = found["decision"]["policy"]
        assert policy["connection_mode"] == "any"
        assert policy["key_narrowing"]["connection_targets"] is True
        assert policy["connection_key_targets"] == [{"kind": "provider", "id": "opencode-go"}]
        assert "key connection narrowing" in found["decision"]["policy_why"].lower()

        blocked = await ask(world, headers={"Heimdall-Connection": str(ids["openai"])})
        assert (blocked.status_code, blocked.json()["error"]["code"]) == (
            403,
            "CONNECTION_NOT_ALLOWED",
        )

        # Tightening the workspace after the key was made is enforced at runtime, without
        # retroactively invalidating the stored key.
        await save_prefs(
            world,
            connection_mode="only",
            connection_targets=(ConnectionTarget("provider", "openai"),),
        )
        disjoint = await ask(world)
        assert (disjoint.status_code, disjoint.json()["error"]["code"]) == (
            403,
            "KEY_HAS_NO_CONNECTION",
        )
        assert await world.app.state.access.key_for(
            world.client.headers["Authorization"].removeprefix("Bearer ")
        )

        await save_prefs(world, connection_mode="any", connection_targets=(), models=frozenset({X}))
        await narrow_key(world, models=[Y], targets=[])
        no_model = await ask(world)
        assert (no_model.status_code, no_model.json()["error"]["code"]) == (
            403,
            "KEY_HAS_NO_MODEL",
        )

        # All of the key's models blocked leaves it none, the same as none on the list.
        for listed in (frozenset({X, Y}), frozenset()):
            await save_prefs(world, models=listed, blocked=frozenset({Y}))
            blocked = await ask(world)
            assert (blocked.status_code, blocked.json()["error"]["code"]) == (
                403,
                "KEY_HAS_NO_MODEL",
            )


# --- Failover and receipts ------------------------------------------------------------------


async def test_failover_stays_in_policy_and_keeps_the_frozen_policy_snapshot(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=one_model()) as world:
        for provider, secret in (
            ("opencode-go", KEYS["opencode-go"]),
            ("opencode-zen", ZEN_KEY),
            ("openai", KEYS["openai"]),
        ):
            await world.connect(
                provider,
                secret,
                label=provider,
                offers=[offer(provider, model=X, maker="anthropic")],
            )
        await save_prefs(
            world,
            connection_mode="only",
            connection_targets=(
                ConnectionTarget("provider", "opencode-go"),
                ConnectionTarget("provider", "opencode-zen"),
            ),
        )

        def respond(request: httpx.Request) -> httpx.Response:
            if "/opencode-go/" in request.url.path:
                return httpx.Response(429, json={"error": {"message": "busy"}})
            return httpx.Response(
                200,
                json={
                    "id": "gen-1",
                    "model": X,
                    "object": "chat.completion",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "hi"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 9,
                        "completion_tokens": 3,
                        "total_tokens": 12,
                    },
                },
            )

        world.upstream.respond = respond
        response = await ask(world)
        assert response.status_code == 200, response.text
        found, shown = await receipt_for(world, response)
        settled = [attempt for attempt in found["attempts"] if attempt["state"] == "settled"]
        assert len(settled) == 1
        assert settled[0]["connection_provider"] == "opencode-zen"
        decision = found["decision"]
        assert decision["policy"]["connection_provider"] == "opencode-go"
        assert decision["policy"]["matched_effect"] == "only"
        assert decision["policy"]["matched_target"] == {
            "kind": "provider",
            "id": "opencode-go",
        }
        assert decision["policy"]["matched_rank"] == 1
        assert "opencode-go" in decision["policy_why"]
        assert not any("/openai/" in request.url.path for request in world.upstream.requests)
        assert KEYS["openai"] not in shown.text
        assert ZEN_KEY not in shown.text


async def test_narrowed_key_errors_do_not_reveal_other_providers_or_connections(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        openai = await world.connect(
            "openai",
            KEYS["openai"],
            label="Secret OpenAI",
            offers=[offer("openai", model=X, maker="anthropic")],
        )
        await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Go",
            offers=[offer("opencode-go", model=Y, maker="openai")],
        )
        await narrow_key(world, targets=[{"kind": "provider", "id": "opencode-go"}])

        blocked = await ask(world, model=X)
        assert (blocked.status_code, blocked.json()["error"]["code"]) == (
            503,
            "NO_SUITABLE_CONNECTION",
        )
        message = blocked.json()["error"]["message"]
        assert "connection_policy" in message
        assert "openai" not in message.lower()
        assert str(openai.id) not in message

        named = await ask(
            world,
            model=X,
            headers={"Heimdall-Connection": str(openai.id)},
        )
        assert (named.status_code, named.json()["error"]["code"]) == (
            403,
            "CONNECTION_NOT_ALLOWED",
        )
        named_message = named.json()["error"]["message"]
        assert "openai" not in named_message.lower()
        assert str(openai.id) not in named_message

        unknown = await ask(
            world,
            model=X,
            headers={"Heimdall-Connection": str(uuid.uuid4())},
        )
        assert (unknown.status_code, unknown.json()["error"]["code"]) == (
            403,
            "CONNECTION_NOT_ALLOWED",
        )
        assert unknown.json()["error"]["message"] == named_message

        allowed = await ask(world, model=Y)
        assert allowed.status_code == 200, allowed.text


async def test_pinned_known_model_without_eligible_offer_is_503_not_404(
    database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        await world.connect(
            "openai",
            KEYS["openai"],
            label="OpenAI",
            offers=[offer("openai", model=Y, maker="openai")],
        )
        await save_prefs(world, pinned_model=X)
        reply = await ask(world)
        assert (reply.status_code, reply.json()["error"]["code"]) == (
            503,
            "NO_SUITABLE_CONNECTION",
        )
        message = reply.json()["error"]["message"]
        assert "no_offer" in message
        assert "no longer available" not in message.lower()


@pytest.mark.parametrize(
    "rules, model",
    [
        ({"pinned_model": X}, "auto"),
        ({"models": frozenset({X})}, "auto"),
        ({"blocked": frozenset({Y})}, "auto"),
        ({}, X),
    ],
)
async def test_a_free_model_the_rules_refuse_does_not_turn_busy_into_unavailable(
    rules: dict[str, Any], model: str, database_url: str, tmp_path: Path
) -> None:
    async with running_app(database_url, tmp_path, pool_file=False, catalog=two_models()) as world:
        limited = await world.connect(
            "openrouter",
            KEYS["openrouter"],
            offers=[offer("openrouter", model=X, maker="anthropic")],
        )
        await world.connect(
            "openai", KEYS["openai"], offers=[offer("openai", model=Y, maker="openai")]
        )
        await save_prefs(world, **rules)
        world.app.state.connection_service.rest_connection(limited.id, for_s=600, rate_limited=True)
        found = await ask(world, model=model)
        assert (found.status_code, found.json()["error"]["code"]) == (429, "PROVIDER_BUSY")
        assert 590 <= int(found.headers["retry-after"]) <= 600
        assert world.upstream.requests == []
