"""Saving routing choices says when fewer than 2 of them can actually serve the workspace now.

Done means:
- Saving succeeds as before: nothing new is refused.
- The reply to a save, and to reading the settings, holds a NO_BACKUP_NOW warning when fewer
  than 2 of the chosen models, or not the pinned one, can be served with the workspace's
  connections (or, with none, by the server's own routed models).
- No warning when 2 can be served, or when nothing limits the choice.
"""

import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api import rediscovery

from .test_integration_e2e import KEYS, offer, running_app
from .test_model_listing import NEW, both, listed
from .test_policy_serving import X, Y, ask, database_url, two_models
from .test_rediscovery import until

__all__ = ["database_url"]

OPERATOR_KEY = "operator-key-for-the-backup-warning"
OPERATOR = {"Authorization": f"Bearer {OPERATOR_KEY}"}


async def put(world: Any, **body: Any) -> dict[str, Any]:
    path = f"/v1/operator/workspaces/{world.workspace}/routing"
    body = {"models": [], "pinned_model": None, **body}
    reply = await world.client.put(path, json=body, headers=OPERATOR)
    assert reply.status_code == 200, reply.text
    shown = await world.client.get(path, headers=OPERATOR)
    assert shown.json() == reply.json()
    saved: dict[str, Any] = reply.json()
    return saved


def no_backup(saved: dict[str, Any]) -> str | None:
    found = [w["message"] for w in saved["warnings"] if w["code"] == "NO_BACKUP_NOW"]
    return found[0] if found else None


async def test_saving_says_when_there_is_no_real_backup(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rediscovery, "CHECK_SECONDS", 0.05)
    env = {"HEIMDALL_OPERATOR_KEY": OPERATOR_KEY}
    async with running_app(
        database_url, tmp_path, pool_file=False, env=env, catalog=two_models()
    ) as world:
        offered = [offer("openai", model=NEW, maker="openai")]
        await world.connect("openai", KEYS["openai"], label="D", offers=offered)
        await world.connect("openrouter", KEYS["openrouter"], label="O", offers=both())

        async def known() -> bool:
            return NEW in await listed(world)

        await until(known)
        assert no_backup(await put(world, models=[NEW, X])) is None
        assert no_backup(await put(world, pinned_model=NEW)) is None

        # The connection that reaches NEW is turned off.
        await world.pool.execute(
            "UPDATE core.connections SET enabled = false WHERE provider = 'openai'"
        )
        said = no_backup(await put(world, models=[NEW, X]))
        assert said is not None and said.startswith("Only 1 ") and X in said
        said = no_backup(await put(world, pinned_model=NEW))
        assert said is not None and NEW in said
        assert (await ask(world)).status_code == 503  # What the warning is about.
        assert no_backup(await put(world, models=[X, Y])) is None
        assert no_backup(await put(world)) is None

        # With no connection, the server's own models serve.
        await world.pool.execute("DELETE FROM core.connections")
        said = no_backup(await put(world, models=[NEW, X]))
        assert said is not None and said.startswith("Only 1 ")
        said = no_backup(await put(world, pinned_model=NEW))
        assert said is not None and NEW in said
        assert no_backup(await put(world, models=[X, Y])) is None
        assert no_backup(await put(world, pinned_model=X)) is None


async def test_a_failed_check_never_fails_a_save(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = {"HEIMDALL_OPERATOR_KEY": OPERATOR_KEY}
    async with running_app(
        database_url, tmp_path, pool_file=False, env=env, catalog=two_models()
    ) as world:

        async def broken(*args: Any) -> None:
            raise RuntimeError("no")

        monkeypatch.setattr(world.app.state.answers, "reachable", broken)
        assert no_backup(await put(world, models=[X, Y])) is None


async def test_a_used_up_plan_is_no_way_to_serve_a_model_now(
    database_url: str, tmp_path: Path
) -> None:
    env = {"HEIMDALL_OPERATOR_KEY": OPERATOR_KEY}
    async with running_app(
        database_url, tmp_path, pool_file=False, env=env, catalog=two_models()
    ) as world:
        await world.connect(
            "opencode-go",
            KEYS["opencode-go"],
            label="Plan",
            offers=[offer("opencode-go", model=X, maker="anthropic")],
        )
        assert no_backup(await put(world, pinned_model=X)) is None
        world.upstream.respond = lambda _: httpx.Response(
            429,
            headers={"x-ratelimit-reset": str(int((time.time() + 3600) * 1000))},
            json={"error": {"type": "usage_limit_reached", "message": "Usage limit reached"}},
        )
        assert (await ask(world)).status_code >= 400
        said = no_backup(await put(world, pinned_model=X))
        assert said is not None and X in said
        # The model is still listed: a used-up plan comes back by itself.
        assert X in await listed(world)
