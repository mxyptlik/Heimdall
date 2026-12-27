"""Ask a hosted decision model which task a request is. Optional: routing works without it.

It is Heimdall's own tool. Whoever runs the server chooses it, and may allow others that a
workspace can choose instead; a workspace can also turn it off. Customers' model lists are about
which models answer them, so they do not apply to it.

It only describes the request. Ordinary code still chooses the model, so the worst that text
inside a request can do is to be taken for another task.

Each reading is a paid call with its own row in core.requests, under the api name "task-reader".
While it runs it holds its worst-case cost and takes one of the workspace's concurrent slots.
Both are normally free again before `read` returns, so the request itself can use them. Only a
slow database can delay that, and then the request may briefly find the slot still taken.
"""

import asyncio
import hashlib
import json
import logging
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import httpx

from .books import book
from .db import DB_ERRORS
from .decider import CAUTION, Decider, number_up_to
from .formats import cost_nanos
from .ledger import Ending, Hold, KeyRevoked, Ledger, OverCap, Suspended, TooManyRunning, Usage
from .provider import ProviderRefused
from .ranking import Task

if TYPE_CHECKING:
    from .calls import Spawn  # Only for its type: calls imports the router, which may use this.
    from .config import ReaderSettings

log = logging.getLogger("heimdall")

API = "task-reader"
OTHER = "other"
MAX_CHARS = 6000
"""The most of a request that is sent, which also limits what a reading can cost."""
EARLIER_CHARS = 400
"""The most of each earlier message."""
CUT_MARK = "\n[... the middle is left out ...]\n"
SURE_ENOUGH = 0.5
"""The least share for a task to be believed. A guess: not tuned on any data yet."""
FAILURES_BEFORE_PAUSE = 3
EXAMPLES = (
    "'try again' after code -> same",
    "'add a footer' after a web page -> same",
    "'use a friendlier tone' after a letter -> same",
    "'what does line 4 do?' after code -> same",
    "'great, go on' -> same",
    "'make a podcast script from it' after a report -> new",
    "'say that in Italian' after a letter -> new",
    "'build a page that shows these numbers' after a query -> new",
    "'invite Tom to lunch' after 'invite Sara to dinner' -> new",
    "'the printer script hangs, look into it' after an essay -> new",
    "'now fix the menu bug' after another bug was fixed -> new",
)
"""Shown with the first question. In tests they helped; examples for each task added nothing."""
ABOUT_THE_TEXT = {400, 403, 413, 422}
"""Refusals that say nothing about the reader itself, so they must not pause it for others."""
PAUSE_S = 5
"""A short fault should not leave requests unread for long. It doubles while the fault lasts."""
LONGEST_PAUSE_S = 60
_ASKING_PART = 0.8
"""Of the whole time allowed. The rest is for settling the cost before `read` returns."""


@dataclass(frozen=True)
class TaskReading:
    task: str | None
    """An id from tasks.json, or None when it fits none or the reader was unsure."""
    share: float | None
    model: str
    cost_nanos: int | None
    new: bool | None = None
    """Whether a different piece of work starts here. None when it did not say."""
    uses_earlier: bool | None = None
    """Whether it needs what the work so far made. Only recorded: acting on it did not help."""
    complaint: bool | None = None
    """Whether the user says that the last answer was wrong or not what they wanted."""


def questions_for(tasks: Mapping[str, Task]) -> dict[str, Any]:
    if OTHER in tasks:
        raise ValueError(f"no task may be called {OTHER!r}")
    return {
        "change": {
            "type": "choice",
            "instructions": f"Does the latest message start a different piece of work? {CAUTION}"
            f" Examples: {'; '.join(EXAMPLES)}.",
            "criteria": {
                "same": "It continues, corrects, checks, extends or asks about the work"
                " already going on",
                "new": "It asks for a different piece of work, even if it is of the same kind",
            },
        },
        "uses": {
            "type": "choice",
            "instructions": "Does the latest message ask to make something out of what the work"
            f" so far produced? {CAUTION}",
            "criteria": {
                "yes": "It needs that result, such as a translation, chart, summary, page or"
                " letter made from it",
                "no": "It could be done without that result",
            },
        },
        "wrong": {
            "type": "choice",
            "instructions": "Does the latest message say that the last result is wrong, broken or"
            f" not what the user asked for? {CAUTION}",
            "criteria": {
                "yes": "It reports a fault in it, says it does not work, or rejects it",
                "no": "It asks for more, changes a wish, asks a question or accepts it",
            },
        },
        "task": {
            "type": "choice",
            "instructions": f"Which task is the user asking for? {CAUTION}",
            "criteria": {**{name: t.does for name, t in tasks.items()}, OTHER: "None of these"},
        },
    }


def in_context(text: str, earlier: Sequence[tuple[str, str]], task: str | None = None) -> str:
    """The latest message with what came before it, since "continue" says nothing alone.

    `task` is what the conversation was about until now. It stands in for everything older, so
    that a long conversation needs neither its full history nor a summary of it.
    """
    if not earlier:
        return shorten(text)
    known = f"The work so far was: {task}\n\n" if task else ""
    talk = "\n".join(f"{role}: {shorten(said, EARLIER_CHARS)}" for role, said in earlier)
    start = (
        f"{known}Earlier in the conversation:\n{talk}\n\n"
        "Latest message, the one to classify:\nuser: "
    )
    return start + shorten(text, MAX_CHARS - len(start))


def shorten(text: str, most: int = MAX_CHARS) -> str:
    """Keep the beginning and the end, where people usually say what they want."""
    if len(text) > most:
        half = (most - len(CUT_MARK)) // 2
        text = text[:half] + CUT_MARK + text[-half:]
    return text.encode("utf-8", "replace").decode()  # Half a character cannot be sent.


def _clean(model: str) -> str:
    return model[:300].replace("\x00", "")


def _usage(data: Any) -> Usage | None:
    """What it cost, if it said, even when the answer itself is of no use."""
    usage = data.get("usage") if isinstance(data, dict) else None
    cost = cost_nanos(usage.get("cost")) if isinstance(usage, dict) else None
    if usage is None or cost is None:
        return None
    model, tokens = data.get("model"), usage.get("input_tokens")
    return Usage(
        cost_nanos=cost,
        served_model=_clean(model) if isinstance(model, str) else None,
        input_tokens=tokens if type(tokens) is int and 0 <= tokens < 2**62 else None,
    )


class _NotAsked(Exception):
    """Our own database was too slow, so the decision model was never asked."""


@dataclass
class _Pause:
    failures: int = 0
    resume_at: float = 0.0
    length: float = PAUSE_S

    def start(self, now: float) -> None:
        self.resume_at = now + self.length

    def over(self) -> None:
        self.failures, self.length = 0, PAUSE_S


class TaskReader:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        key: str,
        model: str,
        input_usd_per_million: Decimal,
        ledger: Ledger,
        tasks: Mapping[str, Task],
        spawn: "Spawn",
        *,
        timeout_s: float = 3,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Any decision model will do that charges only for input and reports shares.

        `spawn` must keep work running after its request has gone, and the app must wait for
        that work before closing the database. `timeout_s` covers everything `read` waits for.
        """
        questions = questions_for(tasks)
        self._decider = Decider(
            client,
            base_url,
            key,
            model,
            input_usd_per_million,
            questions=questions,
            timeout_s=timeout_s,
        )
        self._decision = {
            "reason": "read_task",
            "model": model,
            "questions": hashlib.sha256(json.dumps(questions).encode()).hexdigest()[:12],
        }
        self.model = model
        self.input_usd_per_million = input_usd_per_million
        self._ledger = ledger
        self._tasks = frozenset(tasks)
        self._spawn = spawn
        self._timeout = timeout_s
        self._clock = clock
        self._everyone = _Pause()
        self._each: dict[str, _Pause] = {}
        """Bad answers may be about one customer's texts, so they pause it for that customer."""

    async def read(
        self,
        workspace: str,
        text: str,
        earlier: Sequence[tuple[str, str]] = (),
        *,
        task: str | None = None,
        by: uuid.UUID | None = None,
    ) -> TaskReading | None:
        """None when it could not be read, for any reason. Never raises, and never waits long.

        `task` is what the conversation was about until now, if that is known. `by` is the API
        key that asked, whose own limit counts the cost too.
        """
        if not text.strip():
            return None
        pauses = (self._everyone, self._each.setdefault(workspace, _Pause()))
        trials = [p for p in pauses if p.failures >= FAILURES_BEFORE_PAUSE]
        if any(self._clock() < p.resume_at for p in trials):
            return None
        for pause in trials:
            # One request finds out whether it works again. The others go on without it.
            pause.start(self._clock())
        ask_by = asyncio.get_running_loop().time() + self._timeout * _ASKING_PART
        # Finishes even if the caller leaves or time runs out, so that no hold is left behind.
        work = self._spawn(
            self._work(workspace, in_context(text, earlier, task), ask_by, trials, by)
        )
        try:
            async with asyncio.timeout(self._timeout):
                return await asyncio.shield(work)
        except TimeoutError:
            return None

    async def _work(
        self,
        workspace: str,
        text: str,
        ask_by: float,
        trials: list[_Pause],
        by: uuid.UUID | None,
    ) -> TaskReading | None:
        try:
            found = await self._ask(workspace, text, ask_by, by)
        except (KeyRevoked, OverCap, Suspended, TooManyRunning, _NotAsked) as exc:
            # This is about one workspace or our database, so it says nothing about the reader.
            log.warning("task not read: %s", type(exc).__name__)
            for pause in trials:
                pause.resume_at = self._clock()
            return None
        except ProviderRefused as exc:
            if exc.status in ABOUT_THE_TEXT:
                log.warning("task not read: refused with status %s", exc.status)
                for pause in trials:
                    pause.resume_at = self._clock()
                return None
            self._failed(self._everyone, f"refused with status {exc.status}", trials)
            return None
        except (ValueError, LookupError, TypeError, AttributeError, RecursionError) as exc:
            # Only the kind of error, because its message could contain part of the request.
            self._failed(self._each[workspace], type(exc).__name__, trials)
            return None
        except Exception as exc:
            self._failed(self._everyone, type(exc).__name__, trials)
            return None
        self._everyone.over()
        self._each[workspace].over()
        return found

    def _failed(self, pause: _Pause, why: str, trials: list[_Pause]) -> None:
        pause.failures += 1
        after = ""
        if pause.failures >= FAILURES_BEFORE_PAUSE:
            if pause in trials:  # Not for those sent before the pause that fail only now.
                pause.length = min(2 * pause.length, LONGEST_PAUSE_S)
            pause.start(self._clock())
            after = f"; the reader is paused for {pause.length:.0f} s"
        log.warning("task not read: %s%s", why, after)

    async def _ask(
        self, workspace: str, text: str, ask_by: float, by: uuid.UUID | None
    ) -> TaskReading:
        """One paid call. Whatever happens after the hold, it is settled exactly once."""
        model, held = self._decider.model, self._decider.most(text)
        digest = hashlib.sha256(text.encode()).digest()
        try:
            hold = await self._ledger.reserve(
                workspace,
                model,
                held,
                digest,
                None,
                API,
                model,
                self._decision,
                None,
                hold=Hold(uuid.uuid4(), uuid.uuid4(), by),
            )
        except DB_ERRORS as exc:
            raise _NotAsked from exc
        if not isinstance(hold, Hold):
            raise LookupError("a call without a key cannot be a repeat")
        if asyncio.get_running_loop().time() >= ask_by:
            await book(lambda: self._ledger.release(hold, "TOO_LATE"))
            raise _NotAsked
        try:
            async with asyncio.timeout_at(ask_by):
                content = await self._decider.send(text)
        except ProviderRefused:
            await book(lambda: self._ledger.release(hold, "PROVIDER_REFUSED"))
            raise
        except Exception:
            await self._settle(hold, held, None, Ending("unknown", "PROVIDER_FAILED"))
            raise
        usage = None
        try:
            data = json.loads(content, parse_float=Decimal)
            usage = _usage(data)
            found = self._understand(data, usage)
        except Exception:
            await self._settle(hold, held, usage, Ending("unknown", "PROVIDER_FAILED"))
            raise
        await self._settle(hold, held, usage, Ending("succeeded"))
        return found

    async def _settle(self, hold: Hold, held: int, usage: Usage | None, ending: Ending) -> None:
        if usage is None:
            await book(lambda: self._ledger.settle_unknown(hold, ending))
            return
        if usage.cost_nanos > held:
            log.error("provider billed more than the hold for attempt %s", hold.attempt_id)
        await book(lambda: self._ledger.settle(hold, usage, ending))

    def _understand(self, data: Any, usage: Usage | None) -> TaskReading:
        """Raises for anything other than a clear answer or a clear refusal to answer.

        A choice without a usable share counts as unsure: a guess could not be told from a good
        answer, and routing without a task is always safe. So a model that never reports shares
        is of no use here.
        """
        answer, model = data["answers"]["task"], data["model"]
        if not isinstance(model, str) or not model:
            raise ValueError("unclear source")
        name = share = None
        if answer["type"] != "refusal":
            name = answer["choice"]
            if answer["type"] != "choice" or (name != OTHER and name not in self._tasks):
                raise ValueError("unknown task")
            share = number_up_to((answer.get("probabilities") or {}).get(name), 1)
        believed = name != OTHER and share is not None and share >= SURE_ENOUGH
        return TaskReading(
            task=name if believed else None,
            share=share,
            model=_clean(model),
            cost_nanos=None if usage is None else usage.cost_nanos,
            new=_either(data["answers"].get("change"), "new", "same"),
            uses_earlier=_either(data["answers"].get("uses"), "yes", "no"),
            complaint=_either(data["answers"].get("wrong"), "yes", "no"),
        )


class Readers:
    """The server's own decision model and those a workspace may choose instead."""

    def __init__(
        self, default: TaskReader | None = None, others: Sequence[TaskReader] = ()
    ) -> None:
        self.default = default
        self.offered = {reader.model: reader for reader in others}
        if default is not None and default.model in self.offered:
            self.offered[default.model] = default  # One model, so one record of its faults.

    def chosen(self, choice: str | None) -> TaskReader | None:
        """`choice` is what the workspace saved; None is the server's own setting.

        None is returned for "off", and for a model the server no longer allows: another model
        would get the workspace's text, and cost money, without anyone having chosen it.
        The server's own model is always allowed, also by name and off the list.
        """
        if choice is None or (self.default is not None and choice == self.default.model):
            return self.default
        return self.offered.get(choice)


def make_readers(
    client: httpx.AsyncClient,
    base_url: str,
    key: str,
    default: "ReaderSettings | None",
    choices: Sequence["ReaderSettings"],
    ledger: Ledger,
    tasks: Mapping[str, Task],
    spawn: "Spawn",
) -> Readers:
    def make(settings: "ReaderSettings") -> TaskReader:
        model, price = settings.model, settings.input_usd_per_million
        return TaskReader(client, base_url, key, model, price, ledger, tasks, spawn)

    return Readers(None if default is None else make(default), [make(c) for c in choices])


def _either(answer: Any, yes: str, no: str) -> bool | None:
    said = answer.get("choice") if isinstance(answer, dict) else None
    return {yes: True, no: False}.get(said) if isinstance(said, str) else None
