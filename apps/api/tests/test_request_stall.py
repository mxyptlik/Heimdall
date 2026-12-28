"""A request's offer work stays off the event loop and out of the loop's own thread pool."""

import asyncio
import json
import threading
import time
import uuid
from typing import Any, cast

import pytest
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import Message

from heimdall_api import db
from heimdall_api.access import Access, Limits
from heimdall_api.calls import Call, Calls
from heimdall_api.catalog import load_catalog
from heimdall_api.formats.chat import Chat
from heimdall_api.generate import Answers
from heimdall_api.ledger import Ledger
from heimdall_api.live import LiveRouter
from heimdall_api.preferences import PreferenceStore

from .conftest import new_database
from .test_connection_serving import (
    FakeConnectionStore,
    FakeOfferStore,
    FakePlanStore,
    asking,
    cid,
    connection,
    make_service,
    offer,
    spawn,
)

MODEL = "openai/gpt-5.4"
SLOW_S = 0.5


def sold() -> FakeOfferStore:
    return FakeOfferStore(
        {"openai": [offer("openai", model=MODEL).model_copy(update={"maker": "openai"})]}
    )


async def largest_gap(work: Any) -> tuple[Any, float]:
    worst, done = 0.0, False

    async def beat() -> None:
        nonlocal worst
        last = time.perf_counter()
        while not done:
            await asyncio.sleep(0.005)
            now = time.perf_counter()
            worst, last = max(worst, now - last), now

    task = asyncio.create_task(beat())
    await asyncio.sleep(0.02)
    found = await work
    done = True
    await task
    return found, worst


async def test_an_auto_request_does_not_stall_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[str] = []

    def slowed(name: str) -> None:
        real = getattr(LiveRouter, name)

        def slow(self: LiveRouter, *args: Any, **kwargs: Any) -> Any:
            # Only the view built from this workspace's offers is big.
            if name == "with_offers" or self._offer_context is not None:
                time.sleep(SLOW_S)
                ran.append(name)
            return real(self, *args, **kwargs)

        monkeypatch.setattr(LiveRouter, name, slow)

    slowed("with_offers")
    slowed("decide")
    catalog = load_catalog()
    async with new_database() as database:
        pool = await db.connect(database.url)
        await db.migrate(pool)
        try:
            access = Access(pool)
            api_key = "answers-stall-key-00000000000001"
            workspace = f"ws-{uuid.uuid4().hex[:8]}"
            await access.set_environment(workspace, Limits(1_000_000_000, 1000, 1000), api_key)
            await pool.execute(
                "INSERT INTO core.connections"
                " (id, workspace_id, provider, label, credential, ending)"
                " VALUES ($1, $2, 'openai', 'OpenAI', 'ciphertext', '0001')",
                cid(1),
                workspace,
            )
            chosen = connection("openai", id=cid(1), workspace=workspace, label="OpenAI")
            service = make_service(
                FakeConnectionStore([chosen], {cid(1): "k"}),
                sold(),
                FakePlanStore(),
                cards=catalog.cards,
            )

            class Recorded:
                async def whole(self, call: Call, request: Request | None = None) -> Response:
                    return Response(b"{}", media_type="application/json")

            answers = Answers(
                Ledger(pool, 60),
                access,
                PreferenceStore(pool),
                cast(Calls, Recorded()),
                None,
                LiveRouter(catalog),
                None,
                catalog.models,
                spawn,
                connections=service,
            )
            body = json.dumps(
                {
                    "model": "auto",
                    "messages": [{"role": "user", "content": "hi"}],
                    "max_tokens": 10,
                }
            ).encode()
            sent = False
            never = asyncio.Event()

            async def receive() -> Message:
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                await never.wait()
                return {"type": "http.disconnect"}

            scope = {
                "type": "http",
                "method": "POST",
                "path": "/v1/chat/completions",
                "headers": [],
                "query_string": b"",
                "http_version": "1.1",
                "scheme": "http",
                "server": ("test", 80),
                "client": ("127.0.0.1", 1234),
            }
            request = Request(scope, receive)
            response, gap = await largest_gap(answers.answer(Chat(), request, api_key, None))
            assert response.status_code == 200
            assert ran == ["with_offers", "decide"]
            assert gap < SLOW_S * 0.8
        finally:
            await pool.close()


async def test_catalogs_do_not_use_up_the_loops_own_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Name lookups for provider calls run in the loop's own pool."""
    release = threading.Event()
    service = make_service(
        FakeConnectionStore([connection("openai", id=cid(1))], {cid(1): "k"}), sold()
    )
    monkeypatch.setattr(type(service), "_requested_catalog", lambda self, *args: release.wait(10))
    many = [
        asyncio.create_task(service.catalog_for("ws", format_name="chat", ask=asking()))
        for _ in range(40)
    ]
    await asyncio.sleep(0.1)
    try:
        await asyncio.wait_for(asyncio.to_thread(lambda: None), 2)
    finally:
        release.set()
        await asyncio.gather(*many)
