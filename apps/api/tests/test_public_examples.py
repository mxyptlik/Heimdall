"""The Python examples on the web site run as printed, against a real server."""

import asyncio
import os
import re
import sys
from pathlib import Path

import pytest

from .conftest import Start, Upstream
from .test_step2 import text_stream

EXAMPLES = Path(__file__).parents[3] / "content" / "examples"
GUIDES = EXAMPLES.parent / "docs" / "guides"


@pytest.mark.parametrize("name", ["python-first-request.py", "python-async-request.py"])
async def test_an_example_gets_an_answer(start: Start, upstream: Upstream, name: str) -> None:
    gateway = await start()
    if "async" in name:  # That one asks for a stream.
        upstream.script = lambda *_: text_stream("chat")
    env = {
        **os.environ,
        "HEIMDALL_BASE_URL": str(gateway.client.base_url).rstrip("/"),
        "HEIMDALL_API_KEY": gateway.client.headers["authorization"].removeprefix("Bearer "),
    }
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(EXAMPLES / name),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await asyncio.wait_for(process.communicate(), 60)
    assert process.returncode == 0, err.decode()
    assert out.strip()
    assert len(upstream.calls) == 1


def test_the_guides_show_the_examples_that_were_run() -> None:
    for language, names in {
        "python": ["python-first-request.py", "python-async-request.py"],
        "typescript": ["typescript-first-request.ts"],
    }.items():
        guide = (GUIDES / f"quickstart-{language}.md").read_text("utf-8")
        shown = re.findall(rf"```{language}\n(.*?)```", guide, re.DOTALL)
        for name in names:
            assert (EXAMPLES / name).read_text("utf-8") in shown
