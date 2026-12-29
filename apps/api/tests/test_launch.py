"""What a hosted start needs: the platform's names, IPv6, readiness, and slowed wrong keys."""

import asyncio
import socket
import uuid
from pathlib import Path

import httpx
import pytest

from heimdall_api import wrong_keys
from heimdall_api.config import ConfigError, load_settings

from .conftest import CHAT, KEY, Database, Upstream, launch

NEEDED = {
    "HEIMDALL_API_KEY": KEY,
    "HEIMDALL_CAP_USD": "1",
    "HEIMDALL_WORKSPACE_ID": "w",
    "OPENROUTER_API_KEY": "stand-in",
}


def test_the_platforms_names_are_used_when_ours_are_unset() -> None:
    theirs = {**NEEDED, "DATABASE_URL": "postgresql://db/theirs", "PORT": "9001"}
    found = load_settings(theirs)
    assert (found.database_url, found.port) == ("postgresql://db/theirs", 9001)
    empty = load_settings({**theirs, "HEIMDALL_DATABASE_URL": "", "HEIMDALL_PORT": " "})
    assert (empty.database_url, empty.port) == ("postgresql://db/theirs", 9001)


def test_our_names_win() -> None:
    found = load_settings(
        {
            **NEEDED,
            "DATABASE_URL": "mysql://not-this",
            "PORT": "nonsense",
            "HEIMDALL_DATABASE_URL": "postgresql://db/ours",
            "HEIMDALL_PORT": "9002",
        }
    )
    assert (found.database_url, found.port) == ("postgresql://db/ours", 9002)


@pytest.mark.parametrize("given", [{}, {"DATABASE_URL": "mysql://user:hunter2@db/x"}])
def test_a_missing_or_wrong_database_address_names_both(given: dict[str, str]) -> None:
    with pytest.raises(ConfigError, match="DATABASE_URL") as caught:
        load_settings({**NEEDED, **given})
    assert "hunter2" not in str(caught.value)


def has_ipv6_loopback() -> bool:
    """Some containers have IPv6 turned off, with no ::1 to call."""
    try:
        with socket.socket(socket.AF_INET6) as sock:
            sock.bind(("::1", 0))
    except OSError:
        return False
    return True


async def test_listening_on_ipv6_still_serves_ipv4(
    tmp_path: Path, database: Database, upstream: Upstream
) -> None:
    workspace = f"ws-{uuid.uuid4().hex[:8]}"
    gateway = await launch(tmp_path, database, upstream, workspace, {"HEIMDALL_HOST": "::"})
    try:
        port = gateway.client.base_url.port
        async with httpx.AsyncClient() as client:
            for host in ["127.0.0.1", *(["[::1]"] if has_ipv6_loopback() else [])]:
                reply = await client.get(f"http://{host}:{port}/healthz")
                assert reply.status_code == 200, host
    finally:
        await gateway.client.aclose()
        gateway.kill()


@pytest.mark.own_database
async def test_readiness_follows_the_database_and_liveness_does_not(
    tmp_path: Path, database: Database, upstream: Upstream
) -> None:
    gateway = await launch(tmp_path, database, upstream, "ready", {})
    try:
        assert (await gateway.client.get("/readyz")).json() == {"status": "ok"}
        await database.cut()
        await asyncio.sleep(1.1)  # An answer is kept for a second.
        down = await gateway.client.get("/readyz")
        assert (down.status_code, down.json()) == (503, {"status": "unavailable"})
        assert (await gateway.client.get("/healthz")).status_code == 200
        await database.restore()
        await asyncio.sleep(1.1)
        assert (await gateway.client.get("/readyz")).status_code == 200
    finally:
        await database.restore()
        await gateway.client.aclose()
        gateway.kill()


async def test_wrong_keys_are_slowed_and_valid_ones_never(
    tmp_path: Path, database: Database, upstream: Upstream
) -> None:
    workspace = f"ws-{uuid.uuid4().hex[:8]}"
    gateway = await launch(tmp_path, database, upstream, workspace, {})
    try:
        wrong = {"Authorization": "Bearer wrong-key-wrong-key-wrong-key"}
        for _ in range(wrong_keys.FREE):
            assert (await gateway.client.get("/v1/usage", headers=wrong)).status_code == 401
        slowed = await gateway.client.get("/v1/usage", headers=wrong)
        assert slowed.status_code == 429
        assert slowed.json()["error"]["code"] == "TOO_MANY_WRONG_KEYS"
        assert int(slowed.headers["retry-after"]) >= 1
        assert slowed.elapsed.total_seconds() >= wrong_keys.DELAY_S * 0.9
        model = await gateway.client.post("/v1/chat/completions", json=CHAT, headers=wrong)
        assert model.status_code == 429
        x_api = await gateway.client.get(
            "/v1/usage", headers={"Authorization": "", "x-api-key": "also-wrong"}
        )
        assert x_api.status_code == 429
        # The same address with a good key, and a request with no key at all, are untouched.
        assert (await gateway.client.get("/v1/usage")).status_code == 200
        assert (await gateway.chat()).status_code == 200
        none = await gateway.client.get("/v1/usage", headers={"Authorization": ""})
        assert none.status_code == 401
    finally:
        await gateway.client.aclose()
        gateway.kill()


def test_the_count_is_per_address_forgotten_in_time_and_bounded() -> None:
    now = 0.0
    seen = wrong_keys.WrongKeys(clock=lambda: now)
    for _ in range(wrong_keys.FREE):
        assert seen.wrong("10.0.0.1") is None
    assert seen.wrong("10.0.0.1") == wrong_keys.WINDOW_S
    assert seen.wrong("10.0.0.2") is None
    now = wrong_keys.WINDOW_S
    assert seen.wrong("10.0.0.1") is None
    for n in range(wrong_keys.MOST_ADDRESSES + 50):
        seen.wrong(f"host-{n}")
    assert len(seen) == wrong_keys.MOST_ADDRESSES


def test_one_ipv6_network_is_one_address() -> None:
    seen = wrong_keys.WrongKeys()
    for n in range(wrong_keys.FREE):
        seen.wrong(f"2001:db8:1:2::{n + 1:x}")
    assert seen.wrong("2001:db8:1:2:ffff::1") is not None
    assert seen.wrong("2001:db8:1:3::1") is None
    for _ in range(wrong_keys.FREE):
        seen.wrong("::ffff:10.1.1.1")
    assert seen.wrong("::ffff:10.1.1.2") is None  # IPv4 written as IPv6 stays one by one.


def test_the_deploy_guide_names_every_judge_setting_the_server_needs() -> None:
    guide = (Path(__file__).parents[3] / "docs" / "deploy-railway.md").read_text()
    needed = ("MODEL", "USD_PER_MILLION", "HOST", "WORKSPACE_USD", "SERVER_USD")
    for name in ("HEIMDALL_JUDGE", *(f"HEIMDALL_JUDGE_{part}" for part in needed)):
        assert f"`{name}`" in guide or f"`{name}=on`" in guide, name


def test_a_long_forwarded_address_is_not_stored_whole() -> None:
    counted = wrong_keys.WrongKeys()
    counted.wrong("x" * 15_000)
    assert max(len(who) for who in counted._seen) <= 64
