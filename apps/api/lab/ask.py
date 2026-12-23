"""Put the recorded questions to a hosted decision model and keep what it says.

This is the only part of the lab that can spend money. It has its own limit, and stops before a
call that could go over it. Answers are saved as they arrive, so a stopped run can go on later.
"""

import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path

import httpx

from heimdall_api.decider import VERSION, Decider, Reading
from heimdall_api.provider import ProviderRefused, ProviderUncertain

from .embedllm import DataError, Question

ANSWERS = Path(__file__).parent / "answers"
OPENROUTER = "https://openrouter.ai/api/v1"
AT_ONCE = 8
WAITS_S = (2, 8, 20)
"""Pauses before trying a question again."""

CANDIDATES: Mapping[str, Decimal] = {
    "perplexity/pplx-decider-v1.2": Decimal("0.02"),
    "google/gemini-decision-2": Decimal("0.1"),
    "nvidia/nemotron-3.5-decision-8b": Decimal("0.042"),
    "microsoft/microsoft-decision-1.1": Decimal("0.042"),
    # Free, but limited to 50 questions a day: enough to prove the connection works.
    "nvidia/nemotron-3.5-decision-8b:free": Decimal(0),
    "perplexity/pplx-decider-v1.3:free": Decimal(0),
}
"""Dollars per million tokens read, on 2026-12-22. A dearer host is refused.

Jev is left out on purpose: its contract bars similar or competing products, so it needs
written permission first.
"""


@dataclass(frozen=True)
class Answer:
    id: str
    reading: Reading
    ms: int


@dataclass(frozen=True)
class Answers:
    asked: str
    """The name we asked for."""
    model: str | None
    """The exact version that answered. None before any answer."""
    found: Mapping[str, Answer]


def file_for(model: str, folder: Path = ANSWERS) -> Path:
    return folder / f"{model.replace('/', '__').replace(':', '--')}.jsonl"


def load(path: Path) -> Answers:
    head, *lines = path.read_text(encoding="utf-8").splitlines()
    about = json.loads(head)
    if about["questions"] != VERSION:
        raise DataError(f"{path.name} answers differently worded questions. Move it away first")
    found: dict[str, Answer] = {}
    for number, line in enumerate(lines, 2):
        try:
            row = json.loads(line)
            answer = Answer(row["id"], Reading(**row["reading"]), row["ms"])
        except (ValueError, KeyError, TypeError) as exc:
            raise DataError(f"{path.name} line {number} is damaged. Remove that line") from exc
        if found.setdefault(answer.id, answer) is not answer:
            raise DataError(f"{path.name} answers question {answer.id} twice")
    versions = {a.reading.model for a in found.values()}
    if len(versions) > 1:
        raise DataError(f"{path.name} mixes versions: {', '.join(sorted(versions))}")
    return Answers(about["asked"], next(iter(versions), None), found)


def in_order(questions: Sequence[Question]) -> list[Question]:
    """A fixed shuffle, so the first few are a fair sample of all of them."""
    return sorted(questions, key=lambda q: hashlib.sha256(q.id.encode()).digest())


@dataclass(frozen=True)
class Outcome:
    answered: int
    left: int
    spent_nanos: int
    """Includes the most a call could have cost, where its real cost is unknown."""
    stopped: str | None


def _open(model: str, folder: Path) -> tuple[Path, Answers]:
    path = file_for(model, folder)
    if not path.exists():
        folder.mkdir(exist_ok=True)
        head = json.dumps({"asked": model, "questions": VERSION})
        path.write_text(head + "\n", encoding="utf-8", newline="\n")
    return path, load(path)


async def run(
    decider: Decider,
    questions: Sequence[Question],
    texts: Mapping[str, str],
    limit_nanos: int,
    folder: Path = ANSWERS,
    pause: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> Outcome:
    path, before = _open(decider.model, folder)
    version = before.model
    waiting = [q for q in in_order(questions) if q.id not in before.found]
    total, spent, held, answered = len(waiting), 0, 0, 0
    stopped: str | None = None
    waiting.reverse()  # Taken from the end.

    async def one(q: Question) -> Answer | None:
        """None if the run has to stop."""
        nonlocal spent, held, stopped
        most = decider.most(texts[q.id])
        problem = "it could not be reached"
        for wait in (*WAITS_S, None):
            if stopped:
                return None
            if spent + held + most > limit_nanos:
                stopped = "the spending limit was reached"
                return None
            held += most
            cost, began = most, time.monotonic()
            try:
                reading = await decider.ask(texts[q.id])
                cost = most if reading.cost_nanos is None else reading.cost_nanos
                return Answer(q.id, reading, round(1000 * (time.monotonic() - began)))
            except ProviderRefused as exc:
                cost = 0
                problem = f"it refused with status {exc.status}: {exc.reason or 'no reason given'}"
                if exc.status not in (None, 429):
                    break  # Asking again would not help.
            except ProviderUncertain:
                problem = "it gave no clear answer"
            finally:
                held -= most
                spent += cost
            if wait is not None:
                await pause(wait)
        stopped = stopped or f"{decider.model}, question {q.id}: {problem}"
        return None

    with path.open("a", encoding="utf-8", newline="\n") as file:

        async def worker() -> None:
            nonlocal version, answered, stopped
            while waiting and not stopped:
                answer = await one(waiting.pop())
                if answer is None:
                    return
                version = version or answer.reading.model
                if answer.reading.model != version:
                    stopped = f"the version changed from {version} to {answer.reading.model}"
                    return
                file.write(json.dumps(asdict(answer)) + "\n")
                file.flush()
                answered += 1

        async with asyncio.TaskGroup() as group:
            for _ in range(AT_ONCE):
                group.create_task(worker())
    return Outcome(answered, total - answered, spent, stopped)


async def ask(
    model: str,
    key: str,
    questions: Sequence[Question],
    texts: Mapping[str, str],
    limit_nanos: int,
) -> Outcome:
    async with httpx.AsyncClient() as client:
        # Only public questions are sent, so a host that keeps them does no harm.
        decider = Decider(
            client,
            OPENROUTER,
            key,
            model,
            CANDIDATES[model],
            allow_data_collection=True,
            timeout_s=30,
        )
        return await run(decider, questions, texts, limit_nanos)
