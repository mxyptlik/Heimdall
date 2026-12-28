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

REAL_PROVIDER may name several, with commas. REAL_MODEL, REAL_CALLS_FILE and REAL_SPACING_S are
then given for each as NAME_<PROVIDER>, so each has its own count and its own stop.

Every counted call is noted in <count file>.calls.jsonl: the body we send (never a header), the
status, and for a status that is not 2xx the reply as it came, with ids taken out.

With REAL_PER_MODEL set, a refusal stops only the model asked, not its provider, unless it is
about the account (401, 402, 403 or the daily limit).

With REAL_STANDIN_PORT set (the dry run) every allowed call goes to the stand-in instead.
"""

import asyncio
import json
import os
import re
import socket
import time
import zlib
from pathlib import Path

import httpx

_STANDIN = os.environ.get("REAL_STANDIN_PORT")
_READER = os.environ.get("REAL_READER", "")
_WINDOW = float(os.environ.get("REAL_WINDOW_S", "60"))
_PER_WINDOW = int(os.environ.get("REAL_PER_WINDOW", "19"))
_DECISIONS = "/api/v1/decisions"
_PER_MODEL = bool(os.environ.get("REAL_PER_MODEL"))
_IDS = re.compile(
    r"\b(?:gen|req|chatcmpl|resp|msg|user|org|key|acct|proj)[-_][A-Za-z0-9_-]{6,}"
    r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\b[0-9a-f]{24,}\b"
    r"|(?:sk|AIza)[-_A-Za-z0-9]{12,}"
)
_ID_FIELDS = re.compile(r'("(?:user|user_id|session_id|request_id|prompt_cache_key)"\s*:\s*)"[^"]*"')
_LOCAL = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "::", ""}
_PRICE_LISTS = {"models.dev", "raw.githubusercontent.com"}
# host, chat paths, the start of every path that may be read
_KNOWN = {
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
}


class _Provider:
    def __init__(self, who: str) -> None:
        def given(name: str, default: str | None = None) -> str:
            found = os.environ.get(f"{name}_{who.upper()}", os.environ.get(name, default))
            if found is None:
                raise SystemExit(f"{name} is not set for {who}")
            return found

        self.who = who
        self.host, self.chats, self.reads = _KNOWN[who]
        self.models = set(given("REAL_MODEL").split(","))
        self.file = Path(given("REAL_CALLS_FILE"))
        self.spacing = float(given("REAL_SPACING_S", "0"))
        self.turn = asyncio.Lock()
        free = self.models | ({_READER} if _READER else set())
        if who == "openrouter" and not all(m.endswith(":free") for m in free):
            raise SystemExit("only a :free model may be asked for")


_PROVIDERS = [_Provider(who) for who in os.environ["REAL_PROVIDER"].split(",")]
_BY_HOST = {p.host: p for p in _PROVIDERS}
_OUTSIDE = {*_BY_HOST, *_PRICE_LISTS}
_NAMES = _LOCAL | {os.environ.get("REAL_DB_HOST", "")} | (set() if _STANDIN else _OUTSIDE)
_LIMITED = re.compile(rb"RESOURCE_EXHAUSTED|rate.?limit|quota|billing|credits|\"code\": ?4", re.I)

_lookup = socket.getaddrinfo


def _guarded_lookup(host, *args, **kwargs):
    name = host.decode() if isinstance(host, bytes) else host
    if name is not None and name not in _NAMES and not name.startswith("127."):
        raise socket.gaierror(f"blocked: {name}")
    return _lookup(host, *args, **kwargs)


socket.getaddrinfo = _guarded_lookup


def _change(p: _Provider, **found) -> None:
    """Read, change and write the count. No await inside, so one server cannot race."""
    state = json.loads(p.file.read_text())
    state.update(found)
    p.file.write_text(json.dumps(state))


def _stop(p: _Provider, why: str) -> None:
    _change(p, stop=json.loads(p.file.read_text())["stop"] or why)


def _plain(raw: bytes) -> bytes:
    """A gzipped reply unpacked, as far as it goes."""
    if raw[:2] != b"\x1f\x8b":
        return raw
    try:
        return zlib.decompressobj(31).decompress(raw)
    except zlib.error:
        return raw


def _clean(raw: bytes, most: int = 3000) -> str:
    text = _plain(raw).decode("utf-8", "replace")
    return _IDS.sub("[id]", _ID_FIELDS.sub(r'\1"[id]"', text))[:most]


def _model_of(request: httpx.Request) -> str:
    try:
        return str(json.loads(request.content).get("model", ""))
    except ValueError:
        return ""


def _note(p: _Provider, request: httpx.Request, status: int | None, reply: bytes) -> None:
    entry = {"path": request.url.path, "model": _model_of(request), "status": status,
             "sent": _clean(request.content, 2000)}  # fmt: skip
    if status is None or not 200 <= status < 300 or "decisions" in str(entry):  # Also what the decision model said.
        entry["reply"] = _clean(reply)
    if status == 200 and request.method == "POST" and "reply" not in entry:
        # Save only task phrases actually present in the reply, never the agent prompt.
        entry["sent"] = "[omitted]"
        raw = _plain(reply).decode("utf-8", "replace")
        entry["reply"] = " | ".join(re.findall(
            r"python3 test_calc\.py|return a \+ b|calc\.py|exec_command|apply_patch|Read|Edit|Bash|read|edit|bash|tool_calls|functionCall|STOP",
            raw,
        )[:20])
    with p.file.with_name(p.file.name + ".calls.jsonl").open("a") as out:
        out.write(json.dumps(entry) + "\n")


def _refused(p: _Provider, request: httpx.Request, why: str, status: int | None, seen: bytes):
    seen = _plain(seen)
    whole = status in (401, 402, 403) or b"per-day" in seen or b"per day" in seen
    if not _PER_MODEL or whole:
        _stop(p, why)
        return
    state = json.loads(p.file.read_text())
    models = {**state.get("refused_models", {}), _model_of(request): why}
    _change(p, refused_models=models)


def _wrong(p: _Provider, request: httpx.Request) -> str | None:
    body = json.loads(request.content)
    asked = str(body.get("model", ""))
    if p.who != "openrouter":  # Go and Google are asked for the name without the maker.
        right = asked in p.models | {m.split("/")[-1] for m in p.models}
    elif request.url.path == _DECISIONS:
        right = bool(_READER) and asked == _READER
    else:  # A list of fallback models or a paid extra could cost money.
        right = asked in p.models and not ({"models", "plugins"} & set(body))
    return None if right else "another model was asked for"


def _take(p: _Provider, request: httpx.Request, chat: bool) -> httpx.Response | None:
    """Count one request, or refuse it."""
    state = json.loads(p.file.read_text())
    why = state["stop"] or (None if state["left"] > 0 else "call limit reached")
    if why is None and chat and _model_of(request) in state.get("refused_models", {}):
        why = "this model was refused already"
    if why is None and p.who == "openrouter":
        if sum(time.time() - at < _WINDOW for at in state["times"]) >= _PER_WINDOW:
            why = "too many calls in a minute"
    if chat and why is None:
        why = _wrong(p, request)
    if why:
        blocked = {"path": request.url.path, "model": _model_of(request) if chat else "", "why": why}
        _change(p, refused_here=why, blocked=[*state.get("blocked", []), blocked])
        if not chat:
            raise httpx.ConnectError(f"blocked: {why}", request=request)
        return httpx.Response(
            400,  # A fault of the request: Heimdall rests nothing and pauses nothing for it.
            json={"error": {"code": 400, "message": f"blocked by the test script: {why}"}},
            request=request,
        )
    _change(
        p,
        left=state["left"] - 1,
        made=state["made"] + 1,
        last=time.time(),
        times=[*state["times"], time.time()],
    )
    return None


def _bad(p: _Provider, seen: bytes) -> str | None:
    """What in a 200 reply must stop further calls."""
    if p.who == "go":
        paid = b'"billing_source":"balance"' in seen.replace(b" ", b"")
        return "a reply was billed to the paid balance" if paid else None
    # An error object inside a stream; a model may well write the word "quota" in its answer.
    return "a limit message" if b'"error":{' in seen and _LIMITED.search(seen) else None


class _Watched(httpx.AsyncByteStream):
    def __init__(self, p: _Provider, request: httpx.Request, reply: httpx.Response) -> None:
        self.p, self.request, self.status = p, request, reply.status_code
        self.inner = reply.stream
        self.seen, self.done = b"", False

    async def __aiter__(self):
        async for part in self.inner:
            self.seen = (self.seen + part)[-20000:]
            if why := _bad(self.p, self.seen):
                _refused(self.p, self.request, why, None, self.seen)
            yield part

    async def aclose(self) -> None:
        if not self.done:
            self.done = True
            _note(self.p, self.request, self.status, self.seen)
        await self.inner.aclose()


_send = httpx.AsyncHTTPTransport.handle_async_request


async def _guarded(self, request):
    host, path, method = request.url.host, request.url.path, request.method
    if host in _LOCAL:
        return await _send(self, request)
    p = _BY_HOST.get(host)
    decision = p is not None and p.who == "openrouter" and bool(_READER) and path == _DECISIONS
    chat = p is not None and method == "POST" and (path in p.chats or decision)
    read = p is not None and method == "GET" and path.startswith(p.reads)
    listed = host in _PRICE_LISTS and method == "GET"
    if not (chat or read or listed):
        raise httpx.ConnectError("blocked: not an allowed call", request=request)
    counted = chat or (read and p.who == "google")
    if counted:
        async with p.turn:
            last = json.loads(p.file.read_text()).get("last", 0)
            if not decision:
                await asyncio.sleep(max(0.0, last + p.spacing - time.time()))
            if not_sent := _take(p, request, chat):
                return not_sent
    if _STANDIN:
        request.headers["x-standin-host"] = host
        request.headers["host"] = f"127.0.0.1:{_STANDIN}"
        request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=int(_STANDIN))
    try:
        reply = await _send(self, request)
    except Exception as exc:
        if counted:
            _note(p, request, None, type(exc).__name__.encode())
            _refused(p, request, "the call failed", None, b"")
        raise
    if counted:
        if reply.status_code != 200:  # Read now, so that the stop is in force at once.
            body = b"".join([part async for part in reply.stream])
            await reply.stream.aclose()
            _note(p, request, reply.status_code, body)
            why = f"the provider answered {reply.status_code}"
            _refused(p, request, why, reply.status_code, body)
            reply.stream = httpx.ByteStream(body)
        else:
            reply.stream = _Watched(p, request, reply)
    return reply


httpx.AsyncHTTPTransport.handle_async_request = _guarded
