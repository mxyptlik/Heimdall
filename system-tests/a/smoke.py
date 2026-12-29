"""The harness itself: a server starts and one call goes to the stand-in and back."""

import os
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import Suite, run

suite = Suite()


@suite.case("TL-000")
async def smoke(t):
    names = "GOOGLE_API_KEY OPENCODE_API_KEY OPENROUTER_API_KEY VERCEL_GATEWAY_API_KEY".split()
    assert not [n for n in names if n in os.environ], "a real key is in the environment"
    try:
        socket.create_connection(("192.0.2.1", 443), timeout=1)
    except OSError as exc:
        assert "blocked" in str(exc), exc
    else:
        raise AssertionError("another host was reached")
    w = await t.workspace()
    reply = await w.chat()
    assert reply.status_code == 200, reply.text
    assert len(t.standin.calls) == 1, t.standin.seen
    pooled = await t.workspace(await t.start(pool_file=True))
    assert (await pooled.chat()).status_code == 200


run(suite)
