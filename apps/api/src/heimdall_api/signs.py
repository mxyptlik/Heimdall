"""Signs that work is going badly, read from ordinary traffic. No agent has to help.

A request carries the conversation so far, so it shows what became of the answer before it: which
tools were called, what came back, and what the user said next. The signs therefore belong to the
request before this one, and are saved there. Only their names are kept.

They show trouble well and success poorly. "No trouble seen" is never counted as success.
"""

import hashlib
import json
import re
from collections import OrderedDict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

STUCK = "stuck"
CAME_BACK = "error_came_back"
REPEATING = "repeating"
BAD_CALL = "bad_call"
CUT_OFF = "cut_off"
EMPTY = "empty"
COMPLAINT = "complaint"
OUTSIDE = "outside_trouble"
TROUBLE = frozenset({STUCK, REPEATING, BAD_CALL, CUT_OFF, EMPTY})
"""`error_came_back` is too common in good work to count, and `outside_trouble` is not the model's
fault. Both are only noted."""

TIMES_STUCK = 3
"""How often the same error must be seen, with something else tried in between."""
TIMES_REPEATED = 4
"""At 3, good runs were caught almost as often as bad ones, in 3,800 recorded runs."""
MOST_STEPS = 80
"""How far back to look."""
READ_CHARS = 3000
"""How much of each end of a tool's output is read. Errors are usually at the end."""


@dataclass(frozen=True)
class Step:
    kind: Literal["user", "said", "call", "result"]
    mark: str = ""
    """What tells two calls, or two results, apart. A hash."""
    error: str = ""
    """What tells two errors apart. Empty when the result is not an error."""
    outside: bool = False
    """The error is about a service, a file or a permission."""
    broken: bool = False
    """The call could not be read, or names a tool that does not exist."""
    idle: bool = False
    """The call says nothing, as when an agent waits for a terminal."""


_FAILED = re.compile(
    r"\bexit(?:ed)?(?: with)?(?:[ _]?(?:code|status))?\W{1,4}(?!0\b)\d+"
    r"|^traceback \(most recent call last\)"
    r"|^[ \t]*[1-9]\d* (?:tests? )?fail(?:ed|ing)\b"
    r"|^=+ .*\b[1-9]\d* failed\b"
    r"|^FAILED ",
    re.IGNORECASE | re.MULTILINE,
)
_MAYBE_FAILED = re.compile(r"exit|traceback|fail", re.IGNORECASE)
"""Every branch of `_FAILED` needs one of these words, so a miss rules `_FAILED` out."""
_STARTS_BADLY = re.compile(
    r"\W{0,10}(?:<[a-z_]{1,30}>)?\W{0,10}(?:\w{0,40}error|fatal|failed)\b", re.I
)
_TELLING = re.compile(r"error|exception|fail|fatal|expected|cannot|not found|denied|refused", re.I)
_OUTSIDE = re.compile(
    r"econnrefused|econnreset|enotfound|etimedout|eacces|enoent|enospc"
    r"|connection (?:refused|reset|aborted|timed out)|could not resolve host|name or service not"
    r"|network is unreachable|timed out|rate limit|too many requests|service unavailable"
    r"|bad gateway|permission denied|access is denied|no space left|no such file"
    r"|file not found|command not found|is not recognized as",
    re.IGNORECASE,
)
_CHANGES_EACH_TIME = re.compile(
    r"0x[0-9a-f]+|\b[0-9a-f]{12,}\b|\b\d+(?:\.\d+)?\s?(?:ms|s|sec|seconds)\b"
    r"|\bline \d+|:\d+(?::\d+)?\b|\d{4}-\d\d-\d\d[t ]?|\d\d:\d\d(?::\d\d)?(?:\.\d+)?",
    re.IGNORECASE,
)


MEMORY_SIZE = 50_000
"""How many past results are remembered. Only digests and steps are kept, never the text."""
_MEMORY: OrderedDict[tuple[bytes, bool | None], Step] = OrderedDict()
"""The server's event loop is single threaded, so this needs no lock."""


def _digest(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8", "replace")).digest()


def _hash(text: str) -> str:
    return _digest(text).hex()[:16]


def call(name: Any, arguments: Any, tools: Collection[Any], *, is_json: bool = True) -> Step:
    broken = bool(tools) and name not in tools
    if isinstance(arguments, str) and is_json:
        try:
            arguments = json.loads(arguments or "{}")
        except (ValueError, RecursionError):
            broken = True
    given = arguments.values() if isinstance(arguments, dict) else [arguments]
    return Step(
        "call",
        _hash(json.dumps([name, arguments], sort_keys=True, default=str)),
        broken=broken,
        idle=not any(
            isinstance(v, (str, list, dict)) and v and not str(v).isspace() for v in given
        ),
    )


def _may_have_failed(text: str) -> bool:
    """Whether `_FAILED` could match at all, without running its slow branches."""
    if text.isascii():
        lowered = text.lower()
        return "exit" in lowered or "traceback" in lowered or "fail" in lowered
    # re.IGNORECASE also matches a few non-ASCII letters (İ and ı for i), so non-ASCII text asks it.
    return _MAYBE_FAILED.search(text) is not None


def _failed(text: str) -> bool:
    return _may_have_failed(text) and _FAILED.search(text) is not None


def result(text: str, is_error: bool | None = None) -> Step:
    """`is_error` is what the agent said, if its format can say it."""
    digest = _digest(text)
    key = (digest, is_error)
    found = _MEMORY.get(key)
    if found is not None:
        _MEMORY.move_to_end(key)
        return found
    step = _judge(digest, text, is_error)
    _MEMORY[key] = step
    if len(_MEMORY) > MEMORY_SIZE:
        _MEMORY.popitem(last=False)
    return step


def _judge(digest: bytes, text: str, is_error: bool | None) -> Step:
    mark = digest.hex()[:16]
    if len(text) > 2 * READ_CHARS:
        text = f"{text[:READ_CHARS]}\n{text[-READ_CHARS:]}"
    failed = is_error or _STARTS_BADLY.match(text) or _failed(text)
    if not failed:
        return Step("result", mark)
    lines = [_CHANGES_EACH_TIME.sub("#", line).strip().lower() for line in text.splitlines()]
    lines = [line for line in lines if line]
    telling = [line for line in lines if _TELLING.search(line)] or lines
    # The order can change from run to run, and the last lines name the error itself.
    error = _hash("\n".join(sorted(set(telling[-5:]))))
    return Step("result", mark, error=error, outside=bool(_OUTSIDE.search("\n".join(telling[-5:]))))


def _latest(steps: Sequence[Step]) -> int:
    """Where the model's latest turn starts: its calls, before their results and the user."""
    i = len(steps)
    for kind in ("user", "result", "call"):
        while i and steps[i - 1].kind == kind:
            i -= 1
    return i


def signs(steps: Sequence[Step]) -> tuple[str, ...]:
    """What the latest turn shows. Earlier turns were judged when they were the latest."""
    steps = steps[-MOST_STEPS:]
    start = _latest(steps)
    new = steps[start:]
    found = set()
    if any(s.broken for s in new):
        found.add(BAD_CALL)
    for s in new:
        if s.outside:
            found.add(OUTSIDE)
        elif s.error:
            seen = _returns(steps, start, s.error)
            if seen >= TIMES_STUCK:
                found.add(STUCK)
            elif seen > 1:
                found.add(CAME_BACK)
    if _repeats(steps):
        found.add(REPEATING)
    return tuple(sorted(found))


def _returns(steps: Sequence[Step], start: int, error: str) -> int:
    """How often this error was seen, counting only returns after something else was tried."""
    seen, tried, last = 1, False, {s.mark for s in steps[start:] if s.kind == "call"}
    for s in reversed(steps[:start]):
        if s.kind == "call" and s.mark not in last:
            tried = True
        elif s.kind == "result" and s.error == error and tried:
            seen, tried = seen + 1, False
    return seen


def _repeats(steps: Sequence[Step]) -> bool:
    """The very same call with the very same result, several times running. Waiting is no sign."""
    turns: list[tuple[list[str], list[str]]] = []
    end = len(steps)
    while end and len(turns) < TIMES_REPEATED:
        start = _latest(steps[:end])
        calls = [s.mark for s in steps[start:end] if s.kind == "call"]
        results = [s.mark for s in steps[start:end] if s.kind == "result"]
        if not calls or not results or all(s.idle for s in steps[start:end] if s.kind == "call"):
            return False
        turns.append((calls, results))
        end = start
    return len(turns) == TIMES_REPEATED and all(t == turns[0] for t in turns)


def outcome_of(
    signs: Iterable[str] | None, reports: Sequence[tuple[str, str]]
) -> dict[str, str | None]:
    """How a request turned out, and who says so. A report counts for more than a sign."""
    said = dict(reports)
    for source in ("tests", "user", "judge"):
        if source in said:
            return {"result": "worked" if said[source] == "success" else "failed", "source": source}
    if signs is None:
        return {"result": "unknown", "source": None}
    seen = set(signs)
    if COMPLAINT in seen:
        return {"result": "redone", "source": "observed"}
    if seen & TROUBLE:
        return {"result": "trouble", "source": "observed"}
    return {"result": "no_trouble_seen", "source": "observed"}
