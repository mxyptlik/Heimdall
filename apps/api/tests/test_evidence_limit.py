"""Evidence reads are heavy: they must not use up the database connections other requests need.

At most two run at once on a server and one per workspace, others are told to try later, the same
question shares one read, and a caller that gives up frees its place. The list of kinds that
callers named is bounded.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from heimdall_api import evidence
from heimdall_api.errors import ApiError


class Reads:
    def __init__(self) -> None:
        self.started: list[str] = []
        self.done = asyncio.Event()

    def of(self, name: str) -> Any:
        async def read() -> dict[str, Any]:
            self.started.append(name)
            await self.done.wait()
            return {"name": name}

        return read


async def begun(limit: evidence.Limit, key: tuple[str, str], read: Any) -> "asyncio.Task[Any]":
    task = asyncio.create_task(limit.run(key, read))
    for _ in range(5):
        await asyncio.sleep(0)
    return task


async def refused(limit: evidence.Limit, key: tuple[str, str], read: Any) -> None:
    with pytest.raises(ApiError) as found:
        await limit.run(key, read)
    assert found.value.status == 429 and found.value.retry_after


@pytest.fixture
async def reads() -> AsyncIterator[Reads]:
    found = Reads()
    yield found
    found.done.set()


async def test_two_at_once_and_one_for_each_workspace(reads: Reads) -> None:
    limit = evidence.Limit()
    first = await begun(limit, ("a", "month"), reads.of("a"))
    await refused(limit, ("a", "week"), reads.of("a-week"))
    second = await begun(limit, ("b", "month"), reads.of("b"))
    await refused(limit, ("c", "month"), reads.of("c"))
    assert reads.started == ["a", "b"]
    reads.done.set()
    assert (await first, await second) == ({"name": "a"}, {"name": "b"})
    assert await limit.run(("c", "month"), reads.of("c")) == {"name": "c"}


async def test_the_same_question_shares_one_read(reads: Reads) -> None:
    limit = evidence.Limit()
    waiting = [await begun(limit, ("a", "month"), reads.of("a")) for _ in range(3)]
    waiting[0].cancel()  # one gives up, the others still get the answer
    reads.done.set()
    assert await asyncio.gather(*waiting[1:]) == [{"name": "a"}] * 2
    assert reads.started == ["a"]


async def test_cancelled_and_failed_reads_free_their_place(reads: Reads) -> None:
    limit = evidence.Limit()
    first = await begun(limit, ("a", "month"), reads.of("a"))
    second = await begun(limit, ("b", "month"), reads.of("b"))
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)
    third = await begun(limit, ("a", "week"), reads.of("again"))
    assert reads.started == ["a", "b", "again"]

    async def broken() -> dict[str, Any]:
        raise OSError("gone")

    reads.done.set()
    await asyncio.gather(second, third)
    with pytest.raises(OSError):
        await limit.run(("a", "month"), broken)
    assert await limit.run(("a", "month"), reads.of("after")) == {"name": "after"}


def test_the_kinds_callers_named_are_bounded() -> None:
    row = dict.fromkeys(
        (
            "unknown",
            "judge_reports",
            "reports",
            "successes",
            "cost",
            "followed",
            "trouble",
            "complaints",
        ),
        0,
    )
    rows = [
        {
            **row,
            "origin": "caller",
            "task": f"slug-{i}",
            "model": "m",
            "effort": None,
            "requests": 1,
        }
        for i in range(20_000)
    ]
    rows.append({**rows[0], "task": "often", "requests": 9})
    shown, left_out = evidence.named(rows)
    assert sum(len(k["models"]) for k in shown) == evidence.MOST_NAMED
    assert left_out == 20_001 - evidence.MOST_NAMED
    assert "often" in [k["task"] for k in shown]
