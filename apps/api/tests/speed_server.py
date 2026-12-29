"""The real server, with a page at /speed that says what it has used so far. For tests/speed.py."""

import cProfile
import json
import os
import time
from typing import Any
from urllib.parse import parse_qsl

import asyncpg
import uvicorn

from heimdall_api.app import create_app
from heimdall_api.config import load_settings

trips = 0


def _count(name: str) -> None:
    real = getattr(asyncpg.Connection, name)

    async def counted(self: Any, *args: Any, **kwargs: Any) -> Any:
        global trips
        trips += 1  # Starting and ending a transaction goes through execute, so it counts too.
        return await real(self, *args, **kwargs)

    setattr(asyncpg.Connection, name, counted)


for each in ("execute", "fetch", "fetchrow", "fetchval", "executemany"):
    _count(each)
app = create_app(load_settings())
profile = cProfile.Profile()


async def with_page(scope: Any, receive: Any, send: Any) -> None:
    if scope["type"] != "http" or scope["path"] != "/speed":
        await app(scope, receive, send)
        return
    asked = dict(parse_qsl(scope["query_string"].decode()))
    if "start" in asked:
        profile.enable()
    if "save" in asked:
        profile.disable()
        profile.dump_stats(asked["save"])
    body = json.dumps({"cpu": time.process_time(), "trips": trips}).encode()
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": body})


uvicorn.run(with_page, host="127.0.0.1", port=int(os.environ["HEIMDALL_PORT"]), log_config=None)
