"""Loaded by the server `clients_real.py` starts: the only way out is the one provider named.

REAL_PROVIDER is "go", "openrouter" or "google". For "openrouter", REAL_MODEL may list several
":free" models with commas, and REAL_READER names one ":free" decision model, whose calls share
the same count. No more than REAL_PER_WINDOW calls go out in REAL_WINDOW_S seconds; one more is
refused, not delayed. Every outgoing HTTP call is refused unless it
is to this computer, a list read of that provider (no model runs), one of the two public price
lists, or a chat call of the one model REAL_MODEL while the allowance in REAL_CALLS_FILE lasts.
That file outlives the server and the script, so neither a retry nor another run can pass it.

- go: a refused or failed call, or a reply billed to the balance, stops all further ones.
- openrouter: only a model whose name ends ":free"; answer calls REAL_SPACING_S apart. Decision
  calls are not delayed, since the server gives them under 3 s in all.
- google: every request to Google counts, list reads too; REAL_SPACING_S apart.

With REAL_STANDIN_PORT set (the dry run) every allowed call goes to the stand-in instead.
"""

import asyncio
import json
import os
import re
import socket
import time
from pathlib import Path

import httpx

_WHO = os.environ["REAL_PROVIDER"]
_FILE = Path(os.environ["REAL_CALLS_FILE"])
_MODEL = os.environ["REAL_MODEL"]
_SPACING = float(os.environ.get("REAL_SPACING_S", "0"))
_STANDIN = os.environ.get("REAL_STANDIN_PORT")
_READER = os.environ.get("REAL_READER", "")
_MODELS = set(_MODEL.split(","))
_WINDOW = float(os.environ.get("REAL_WINDOW_S", "60"))
_PER_WINDOW = int(os.environ.get("REAL_PER_WINDOW", "19"))
_DECISIONS = "/api/v1/decisions"
_LOCAL = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "::", ""}
_PRICE_LISTS = {"models.dev", "raw.githubusercontent.com"}
# host, chat paths, the start of every path that may be read
_HOST, _CHATS, _READS = {
    "go": ("opencode.ai", {"/inference/go/openai/v1/chat/completions"}, "/inference/go/"),
    "openrouter": (
        "openrouter.ai",
        {"/api/v1/chat/completions", "/api/v1/messages", "/api/v1/responses"},
        "/api/v1/",
    ),
    "google": (
        "generativelanguage.googleapis.com",
        {"/v1beta/openai/chat/completions"},
        "/v1beta/models",
    ),
}[_WHO]
if _WHO == "openrouter" and not all(
    m.endswith(":free") for m in _MODELS | ({_READER} if _READER else set())
):
    raise SystemExit("only a :free model may be asked for")
_OUTSIDE = {_HOST, *_PRICE_LISTS}
_NAMES = _LOCAL | {os.environ.get("REAL_DB_HOST", "")} | (set() if _STANDIN else _OUTSIDE)
_LIMITED = re.compile(rb"RESOURCE_EXHAUSTED|rate.?limit|quota|billing|credits|\"code\": ?4", re.I)

_lookup = socket.getaddrinfo


def _guarded_lookup(host, *args, **kwargs):
    name = host.decode() if isinstance(host, bytes) else host
    if name is not None and name not in _NAMES and not name.startswith("127."):
        raise socket.gaierror(f"blocked: {name}")
    return _lookup(host, *args, **kwargs)


socket.getaddrinfo = _guarded_lookup


def _change(**found) -> None:
    """Read, change and write the count. No await inside, so one server cannot race."""
    state = json.loads(_FILE.read_text())
    state.update(found)
    _FILE.write_text(json.dumps(state))


def _stop(why: str) -> None:
    _change(stop=json.loads(_FILE.read_text())["stop"] or why)


def _wrong(request: httpx.Request) -> str | None:
    body = json.loads(request.content)
    asked = str(body.get("model", ""))
    if _WHO != "openrouter":  # Go and Google are asked for the name without the maker.
        right = asked in (_MODEL, _MODEL.split("/")[-1])
    elif request.url.path == _DECISIONS:
        right = bool(_READER) and asked == _READER
    else:  # A list of fallback models or a paid extra could cost money.
        right = asked in _MODELS and not ({"models", "plugins"} & set(body))
    return None if right else "another model was asked for"


def _take(request: httpx.Request, chat: bool) -> None:
    """Count one request, or refuse it."""
    state = json.loads(_FILE.read_text())
    why = state["stop"] or (None if state["left"] > 0 else "call limit reached")
    if why is None and _WHO == "openrouter":
        if sum(time.time() - at < _WINDOW for at in state["times"]) >= _PER_WINDOW:
            why = "too many calls in a minute"
    if chat and why is None:
        why = _wrong(request)
    if why:
        _change(refused_here=why)
        raise httpx.ConnectError(f"blocked: {why}", request=request)
    _change(
        left=state["left"] - 1,
        made=state["made"] + 1,
        last=time.time(),
        times=[*state["times"], time.time()],
    )


def _bad(seen: bytes) -> str | None:
    """What in a 200 reply must stop further calls."""
    if _WHO == "go":
        paid = b'"billing_source":"balance"' in seen.replace(b" ", b"")
        return "a reply was billed to the paid balance" if paid else None
    # An error object inside a stream; a model may well write the word "quota" in its answer.
    return "a limit message" if b'"error":{' in seen and _LIMITED.search(seen) else None


class _Watched(httpx.AsyncByteStream):
    def __init__(self, inner: httpx.AsyncByteStream) -> None:
        self.inner = inner

    async def __aiter__(self):
        tail = b""
        async for part in self.inner:
            tail = (tail + part)[-20000:]
            if why := _bad(tail):
                _stop(why)
            yield part

    async def aclose(self) -> None:
        await self.inner.aclose()


_send = httpx.AsyncHTTPTransport.handle_async_request
_turn = asyncio.Lock()


async def _guarded(self, request):
    host, path, method = request.url.host, request.url.path, request.method
    if host in _LOCAL:
        return await _send(self, request)
    decision = bool(_READER) and path == _DECISIONS
    chat = host == _HOST and method == "POST" and (path in _CHATS or decision)
    read = host == _HOST and method == "GET" and path.startswith(_READS)
    listed = host in _PRICE_LISTS and method == "GET"
    if not (chat or read or listed):
        raise httpx.ConnectError("blocked: not an allowed call", request=request)
    counted = chat or (read and _WHO == "google")
    if counted:
        async with _turn:
            last = json.loads(_FILE.read_text()).get("last", 0)
            if not decision:
                await asyncio.sleep(max(0.0, last + _SPACING - time.time()))
            _take(request, chat)
    if _STANDIN:
        request.headers["x-standin-host"] = host
        request.headers["host"] = f"127.0.0.1:{_STANDIN}"
        request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=int(_STANDIN))
    try:
        reply = await _send(self, request)
    except Exception:
        if counted:
            _stop("the call failed")
        raise
    if counted:
        if reply.status_code != 200:
            _stop(f"the provider answered {reply.status_code}")
        reply.stream = _Watched(reply.stream)
    return reply


httpx.AsyncHTTPTransport.handle_async_request = _guarded
