"""Task D: several worker processes share one port and one ledger."""

import asyncio
import json
import logging
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api import app as app_module
from heimdall_api.config import ConfigError, load_settings
from heimdall_api.log_setup import _without_query

from .conftest import (
    CHAT,
    HOLD,
    HOLD_NANOS,
    KEY,
    OPERATOR_KEY,
    POOL,
    Database,
    Google,
    Upstream,
    free_port,
)
from .test_step2 import HOLD_STREAM, text_stream
from .test_step4 import address

GOOD_ENV = {
    "HEIMDALL_DATABASE_URL": "postgresql://u:pass@db.example/x",
    "HEIMDALL_API_KEY": "k" * 32,
    "OPENROUTER_API_KEY": "provider-secret",
    "HEIMDALL_WORKSPACE_ID": "ws",
    "HEIMDALL_CAP_USD": "1",
}
POLL_S = 0.05
START_S = 60.0
REQUEST_S = 60.0
STOP_S = 30.0
SETTLE_S = 12.0


async def _within[T](work: Awaitable[T], seconds: float, what: str) -> T:
    """Await something with a limit, failing with a clear message instead of hanging."""
    limit = asyncio.timeout(seconds)
    try:
        async with limit:
            return await work
    except TimeoutError:
        if limit.expired():
            pytest.fail(f"{what} took longer than {seconds:g} s")
        raise


async def _wait_for(check: Callable[[], bool], seconds: float, what: str) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        await asyncio.sleep(POLL_S)
    pytest.fail(f"{what} within {seconds:g} s")


def _alive(pid: int) -> bool:
    """Whether a process is still running. On Windows os.kill(pid, 0) would kill it."""
    if sys.platform == "win32":
        import ctypes

        win_dll: Any = ctypes.WinDLL
        kernel32: Any = win_dll("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.WaitForSingleObject.restype = ctypes.c_uint32
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return bool(kernel32.WaitForSingleObject(handle, 0) == 0x00000102)  # WAIT_TIMEOUT
        finally:
            kernel32.CloseHandle(handle)
    if Path("/proc").is_dir():
        try:
            state = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return False
        except PermissionError:
            return True
        end = state.rfind(")")
        if end != -1 and state[end + 2 : end + 3] in ("Z", "X"):
            return False  # Reaped by its parent, or waiting for one that no longer exists.
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class Workers:
    def __init__(
        self, client: httpx.AsyncClient, process: subprocess.Popen[bytes], log: Path
    ) -> None:
        self.client = client
        self.process = process
        self.log = log

    def text(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

    def tail(self, lines: int = 20) -> str:
        found = self.text().splitlines()
        return "\n".join(found[-lines:]) or "(no log output)"

    def worker_pids(self) -> list[int]:
        found = re.findall(r"Started server process \[(\d+)\]", self.text())
        return sorted({int(pid) for pid in found})

    def all_pids(self) -> list[int]:
        return sorted({self.process.pid, *self.worker_pids()})

    async def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            async with asyncio.timeout(REQUEST_S):
                return await self.client.request(method, path, **kwargs)
        except TimeoutError:
            pytest.fail(f"{method} {path} got no answer within {REQUEST_S:g} s:\n{self.tail()}")
        except httpx.TimeoutException as exc:
            pytest.fail(f"{method} {path} timed out ({type(exc).__name__}):\n{self.tail()}")

    async def chat(
        self, key: str | None = None, body: dict[str, Any] | None = None
    ) -> httpx.Response:
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        content = json.dumps(body or CHAT)
        return await self.request("POST", "/v1/chat/completions", content=content, headers=headers)

    async def usage(self) -> dict[str, str]:
        reply = await self.request("GET", "/v1/usage")
        assert reply.status_code == 200, reply.text
        data: dict[str, str] = reply.json()
        return data

    async def settled(self, spent: str, seconds: float = SETTLE_S) -> None:
        usage: dict[str, str] = {}
        deadline = time.monotonic() + seconds
        try:
            async with asyncio.timeout(seconds):
                while True:
                    usage = await self.usage()
                    if (usage["held"], usage["spent"]) == ("0.000000000", spent):
                        return
                    if time.monotonic() >= deadline:
                        break
                    await asyncio.sleep(0.1)
        except TimeoutError:
            pass
        pytest.fail(f"never settled at {spent} within {seconds:g} s: {usage}\n{self.tail()}")

    async def stop(self, limit: float = STOP_S) -> list[int]:
        """Stop the server as a shutdown signal does. Returns pids that outlived that wait.

        Anything still running afterwards is killed before this returns, even on failure.
        """
        if self.process.poll() is None:
            try:
                if sys.platform == "win32":
                    self.process.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    self.process.terminate()
            except OSError:
                pass
            try:
                await asyncio.to_thread(self.process.wait, limit)
            except subprocess.TimeoutExpired:
                pass
        pids = self.all_pids()
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline and any(_alive(pid) for pid in pids):
            await asyncio.sleep(POLL_S)
        left = [pid for pid in pids if _alive(pid)]
        await self.force_stop()
        if not self.client.is_closed:
            with suppress(TimeoutError):
                async with asyncio.timeout(5):
                    await self.client.aclose()
        return left

    async def force_stop(self) -> list[int]:
        """Kill every process of the server and wait, with a limit, for it to go."""
        pids = set(self.all_pids())
        if sys.platform != "win32":
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(self.process.pid, signal.SIGTERM)
        for pid in pids:
            if _alive(pid):
                with suppress(OSError):
                    os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and any(_alive(pid) for pid in pids):
            await asyncio.sleep(POLL_S)
        hard = getattr(signal, "SIGKILL", signal.SIGTERM)
        if sys.platform != "win32":
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(self.process.pid, hard)
        for pid in set(self.all_pids()) | pids:
            if _alive(pid):
                with suppress(OSError):
                    os.kill(pid, hard)
        if self.process.poll() is None:
            with suppress(OSError):
                self.process.kill()
        with suppress(subprocess.TimeoutExpired):
            self.process.wait(5)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and any(_alive(pid) for pid in pids):
            await asyncio.sleep(POLL_S)
        return [pid for pid in pids if _alive(pid)]

    async def crash(self) -> None:
        """Kill every process at once, as a power cut would."""
        hard = getattr(signal, "SIGKILL", signal.SIGTERM)
        pids = set(self.all_pids())
        if sys.platform != "win32":
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(self.process.pid, hard)
        for pid in pids:
            with suppress(OSError):
                os.kill(pid, hard)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            alive = [pid for pid in self.all_pids() if _alive(pid)]
            if not alive:
                break
            for pid in alive:
                with suppress(OSError):
                    os.kill(pid, hard)
            await asyncio.sleep(0.1)
        with suppress(subprocess.TimeoutExpired):
            self.process.wait(5)
        if not self.client.is_closed:
            with suppress(TimeoutError):
                async with asyncio.timeout(5):
                    await self.client.aclose()


async def start_workers(
    folder: Path,
    database: Database,
    upstream: Upstream,
    workspace: str,
    extra: dict[str, str] | None = None,
    workers: int = 2,
) -> Workers:
    pool = folder / "pool.json"
    pool.write_text(json.dumps(POOL))
    port = free_port()
    key = KEY if workspace == "shared" else f"{KEY}-{workspace}"
    env = {
        **os.environ,
        "HEIMDALL_DATABASE_URL": database.url,
        "HEIMDALL_API_KEY": key,
        "OPENROUTER_API_KEY": "stand-in",
        "HEIMDALL_WORKSPACE_ID": workspace,
        "HEIMDALL_CAP_USD": "1",
        "HEIMDALL_OFFER_INTERVAL_S": "0",
        "HEIMDALL_POOL_FILE": str(pool),
        "HEIMDALL_PROVIDER_URL": upstream.url,
        "HEIMDALL_PROVIDER_TIMEOUT_S": "40",
        "HEIMDALL_PORT": str(port),
        "HEIMDALL_REQUESTS_PER_MINUTE": "100000",
        "HEIMDALL_CONCURRENT_REQUESTS": "10000",
        "HEIMDALL_OPERATOR_KEY": OPERATOR_KEY,
        "HEIMDALL_GOOGLE_CLIENT_ID": "our-client",
        "HEIMDALL_GOOGLE_CLIENT_SECRET": "stand-in",
        "HEIMDALL_PUBLIC_URL": f"http://127.0.0.1:{port}",
        "HEIMDALL_SMTP_HOST": "127.0.0.1",
        "HEIMDALL_SMTP_PORT": str(upstream.mail_port),
        "HEIMDALL_MAIL_FROM": "invites@heimdall.example",
        "HEIMDALL_OIDC_ISSUER": f"{upstream.url}/google",
        "HEIMDALL_WORKERS": str(workers),
        **(extra or {}),
    }
    log_path = folder / f"workers-{port}.log"
    log = log_path.open("wb")
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if sys.platform == "win32" else 0
    process = subprocess.Popen(
        [sys.executable, "-m", "heimdall_api"],
        env=env,
        stdout=log,
        stderr=log,
        creationflags=flags,
        start_new_session=sys.platform != "win32",
    )
    log.close()
    client = httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}",
        headers={"Authorization": f"Bearer {key}"},
        timeout=REQUEST_S,
        limits=httpx.Limits(max_connections=300),
    )
    server = Workers(client, process, log_path)
    try:
        await _wait_until_ready(server, workers)
    except BaseException:
        await server.stop()
        raise
    return server


async def _wait_until_ready(server: Workers, workers: int) -> None:
    deadline = time.monotonic() + START_S
    last = "no worker started"
    while time.monotonic() < deadline:
        if server.process.poll() is not None:
            pytest.fail(
                f"the server exited with {server.process.returncode} before it was ready:"
                f"\n{server.tail()}"
            )
        alive = [pid for pid in server.worker_pids() if _alive(pid)]
        if len(alive) >= workers:
            remaining = max(0.1, deadline - time.monotonic())
            try:
                async with asyncio.timeout(min(5.0, remaining)):
                    reply = await server.client.get("/healthz")
                if reply.status_code == 200:
                    return
                last = f"/healthz answered {reply.status_code}: {reply.text}"
            except TimeoutError:
                last = "/healthz did not answer"
            except httpx.TransportError as exc:
                last = f"/healthz failed: {type(exc).__name__}"
        else:
            last = f"only {len(alive)} of {workers} workers are running"
        await asyncio.sleep(0.1)
    pytest.fail(f"workers did not start within {START_S:g} s ({last}):\n{server.tail()}")


def test_workers_setting_defaults_to_one() -> None:
    assert load_settings(GOOD_ENV).workers == 1


@pytest.mark.parametrize("value", ["1", "2", "64"])
def test_workers_setting_is_read(value: str) -> None:
    assert load_settings(GOOD_ENV | {"HEIMDALL_WORKERS": value}).workers == int(value)


@pytest.mark.parametrize("value", ["0", "65", "-1", "1.5", "many", ""])
def test_bad_workers_setting_is_refused(value: str) -> None:
    with pytest.raises(ConfigError, match="HEIMDALL_WORKERS"):
        load_settings(GOOD_ENV | {"HEIMDALL_WORKERS": value})


def test_offer_interval_defaults_to_an_hour() -> None:
    assert load_settings(GOOD_ENV).offer_interval_s == 3600


@pytest.mark.parametrize("value", ["0", "60", "3600", "86400"])
def test_offer_interval_setting_is_read(value: str) -> None:
    assert load_settings(GOOD_ENV | {"HEIMDALL_OFFER_INTERVAL_S": value}).offer_interval_s == float(
        value
    )


@pytest.mark.parametrize("value", ["-1", "59", "86401", "many", "nan", "inf"])
def test_bad_offer_interval_setting_is_refused(value: str) -> None:
    with pytest.raises(ConfigError, match="HEIMDALL_OFFER_INTERVAL_S"):
        load_settings(GOOD_ENV | {"HEIMDALL_OFFER_INTERVAL_S": value})


@pytest.mark.parametrize("workers", ["0", "65", "many"])
def test_a_wrong_setting_stops_with_one_clear_line(workers: str) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("HEIMDALL_")}
    env.update(
        {
            "HEIMDALL_DATABASE_URL": "postgresql://u:pass@127.0.0.1:1/x",
            "HEIMDALL_API_KEY": "k" * 32,
            "OPENROUTER_API_KEY": "stand-in",
            "HEIMDALL_WORKSPACE_ID": "workers",
            "HEIMDALL_CAP_USD": "1",
            "HEIMDALL_WORKERS": workers,
            "HEIMDALL_PORT": str(free_port()),
            "HEIMDALL_PROVIDER_URL": "http://127.0.0.1:1",
        }
    )
    done = subprocess.run(
        [sys.executable, "-m", "heimdall_api"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    lines = [line for line in (done.stdout + done.stderr).splitlines() if line.strip()]
    assert done.returncode == 1
    assert lines == ["configuration error: HEIMDALL_WORKERS must be a whole number from 1 to 64"]


def test_a_worker_with_a_wrong_setting_exits_with_one_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken() -> None:
        raise ConfigError("HEIMDALL_WORKERS must be a whole number from 1 to 64")

    monkeypatch.setattr(app_module, "load_settings", broken)
    with pytest.raises(SystemExit) as stopped:
        app_module.from_environment()
    assert stopped.value.code == (
        "configuration error: HEIMDALL_WORKERS must be a whole number from 1 to 64"
    )


def test_sign_in_codes_are_removed_from_access_log_lines() -> None:
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        (
            "127.0.0.1:1234",
            "GET",
            "/auth/callback?state=secret-state&code=one-use-code",
            "1.1",
            303,
        ),
        None,
    )
    assert _without_query(record)
    assert record.getMessage() == '127.0.0.1:1234 - "GET /auth/callback HTTP/1.1" 303'


@pytest.mark.own_database
async def test_one_worker_runs_as_one_process(
    tmp_path: Path, database: Database, upstream: Upstream
) -> None:
    workspace = f"w-{uuid.uuid4().hex[:8]}"
    server = await start_workers(tmp_path, database, upstream, workspace, workers=1)
    try:
        assert server.worker_pids() == [server.process.pid]
        assert (await server.usage())["cap"] == "1.000000000"
    finally:
        await server.stop()


@pytest.mark.own_database
async def test_two_workers_bill_every_call_once(
    tmp_path: Path, database: Database, upstream: Upstream
) -> None:
    upstream.cost = "0.0001"
    workspace = f"w-{uuid.uuid4().hex[:8]}"
    server = await start_workers(tmp_path, database, upstream, workspace)
    try:
        assert len(server.worker_pids()) == 2
        assert all(_alive(pid) for pid in server.all_pids())
        replies = await asyncio.gather(*(server.chat() for _ in range(200)))
        codes = [reply.status_code for reply in replies]
        assert codes == [200] * 200, [reply.text for reply in replies if reply.status_code != 200][
            :3
        ]
        await server.settled("0.020000000")
        rows = await _within(
            database.rows(
                "SELECT state, count(*) AS n, sum(cost_nanos) AS cost"
                " FROM core.attempts GROUP BY state"
            ),
            10,
            "reading the attempts",
        )
        assert [(row["state"], row["n"], row["cost"]) for row in rows] == [
            ("settled", 200, 20_000_000)
        ]
        assert len(upstream.calls) == 200
    finally:
        await server.stop()


@pytest.mark.own_database
async def test_two_workers_never_pass_the_cap(
    tmp_path: Path, database: Database, upstream: Upstream
) -> None:
    upstream.delay, upstream.cost = 1.5, HOLD
    cap = f"0.{HOLD_NANOS * 10:09d}"
    workspace = f"w-{uuid.uuid4().hex[:8]}"
    server = await start_workers(
        tmp_path, database, upstream, workspace, extra={"HEIMDALL_CAP_USD": cap}
    )
    try:
        replies = await asyncio.gather(*(server.chat() for _ in range(200)))
        codes = Counter(reply.status_code for reply in replies)
        assert (codes[200], codes[402]) == (10, 190), (
            dict(codes),
            [reply.text for reply in replies if reply.status_code not in (200, 402)][:3],
        )
        assert len(upstream.calls) == 10
        usage = await server.usage()
        assert usage["spent"] == usage["cap"] == cap
        assert (usage["held"], usage["remaining"]) == ("0.000000000", "0.000000000")
    finally:
        await server.stop()


@pytest.mark.own_database
async def test_stopping_ends_both_workers(
    tmp_path: Path, database: Database, upstream: Upstream
) -> None:
    workspace = f"w-{uuid.uuid4().hex[:8]}"
    server = await start_workers(tmp_path, database, upstream, workspace)
    parent = server.process.pid
    workers = server.worker_pids()
    assert len(workers) == 2
    try:
        assert (await server.request("GET", "/healthz")).status_code == 200
        assert all(_alive(pid) for pid in [parent, *workers])
        left = await server.stop()
        assert left == []
        assert not any(_alive(pid) for pid in [parent, *workers])
    finally:
        await server.stop()


@pytest.mark.own_database
@pytest.mark.parametrize("workers", [1, 2])
async def test_stopping_lets_a_running_stream_finish(
    tmp_path: Path, database: Database, upstream: Upstream, workers: int
) -> None:
    workspace = f"w-{uuid.uuid4().hex[:8]}"
    release = asyncio.Event()
    events = text_stream("chat")
    middle = next(i for i, event in enumerate(events) if b"hello" in event) + 1
    upstream.script = lambda *_: [*events[:middle], release, *events[middle:]]
    server = await start_workers(tmp_path, database, upstream, workspace, workers=workers)
    parent = server.process.pid
    children = server.worker_pids()
    call: asyncio.Task[httpx.Response] | None = None
    stopping: asyncio.Task[list[int]] | None = None
    try:
        call = asyncio.create_task(server.chat(body={**CHAT, "stream": True}))
        await _wait_for(lambda: bool(upstream.calls), 15, "the provider was not called")
        stopping = asyncio.create_task(server.stop())
        await _wait_for(
            lambda: "Shutting down" in server.text(),
            15,
            "the server did not begin shutting down",
        )
        release.set()
        reply = await _within(call, 30, "the running stream did not finish")
        left = await _within(stopping, 2 * STOP_S + 10, "the server did not finish stopping")
        assert reply.status_code == 200, reply.text
        assert reply.content == b"".join(events)
        assert left == []
        assert not any(_alive(pid) for pid in [parent, *children])
    finally:
        release.set()
        if call is not None and not call.done():
            call.cancel()
            with suppress(asyncio.CancelledError, httpx.HTTPError, OSError, TimeoutError):
                async with asyncio.timeout(10):
                    await call
        if stopping is not None and not stopping.done():
            with suppress(TimeoutError, asyncio.CancelledError):
                async with asyncio.timeout(2 * STOP_S + 10):
                    await stopping
        await server.stop()


@pytest.mark.own_database
async def test_every_worker_hides_sign_in_codes_in_the_log(
    tmp_path: Path, database: Database, upstream: Upstream, google: Google
) -> None:
    workspace = f"w-{uuid.uuid4().hex[:8]}"
    server = await start_workers(tmp_path, database, upstream, workspace)
    try:
        email = address("worker")
        made = await server.request(
            "POST",
            "/v1/operator/workspaces",
            json={"name": "Workers", "owner_email": email, "cap_usd": "1"},
            headers={"Authorization": f"Bearer {OPERATOR_KEY}"},
        )
        assert made.status_code == 201, made.text
        site = str(server.client.base_url).rstrip("/")
        async with httpx.AsyncClient(
            base_url=site, headers={"Origin": site}, timeout=30
        ) as visitor:
            begun = await _within(
                visitor.get("/auth/sign-in", params={"return_to": "/"}),
                30,
                "sign-in page",
            )
            assert begun.status_code == 303, begun.text
            state, code = google.approve(begun.headers["location"], email)
            reply = await _within(
                visitor.get("/auth/callback", params={"state": state, "code": code}),
                30,
                "sign-in callback",
            )
            assert reply.status_code == 303, reply.text
        secrets = [state, code]

        async def probe(n: int) -> None:
            secret = f"never-log-this-code-{n}"
            secrets.append(secret)
            asked = await server.request(
                "GET",
                "/healthz",
                params={"state": "never-log-this-state", "code": secret},
                headers={"Connection": "close"},
            )
            assert asked.status_code == 200

        await asyncio.gather(*(probe(n) for n in range(100)))
        await _wait_for(
            lambda: server.text().count("/healthz") >= 2,
            10,
            "the access log did not show the probes",
        )
        log = server.text()
        assert "/auth/callback" in log
        assert "code=" not in log and "state=" not in log
        for secret in secrets:
            assert secret not in log
    finally:
        await server.stop()


@pytest.mark.own_database
async def test_two_workers_keep_books_never_settle_a_call_twice(
    tmp_path: Path, database: Database, upstream: Upstream
) -> None:
    workspace = f"w-{uuid.uuid4().hex[:8]}"
    paused = asyncio.Event()  # Never set: the call stays in flight until the server is killed.
    events = text_stream("chat")
    upstream.script = lambda *_: [events[0], paused]
    upstream.headers = {"x-generation-id": "gen-workers-1"}
    server = await start_workers(tmp_path, database, upstream, workspace)
    call: asyncio.Task[httpx.Response] | None = None
    try:
        call = asyncio.create_task(server.chat(body={**CHAT, "stream": True}))
        await _wait_for(lambda: bool(upstream.calls), 10, "the provider was not called")
        assert upstream.calls

        async def known() -> bool:
            (row,) = await _within(
                database.rows(
                    "SELECT count(*) AS n FROM core.attempts"
                    " WHERE provider_request_id = 'gen-workers-1'"
                ),
                10,
                "reading the accepted attempt",
            )
            return bool(row["n"] == 1)

        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not await known():
            await asyncio.sleep(0.05)
        assert await known()
        await server.crash()
    finally:
        if call is not None:
            call.cancel()
            with suppress(asyncio.CancelledError, httpx.HTTPError, OSError, TimeoutError):
                async with asyncio.timeout(10):
                    await call
        await server.stop()
    await _within(
        database.rows("UPDATE core.attempts SET lease_expires_at = now()"),
        10,
        "expiring the attempt lease",
    )
    again = await start_workers(tmp_path, database, upstream, workspace)
    try:
        usage: dict[str, str] = {}
        try:
            async with asyncio.timeout(SETTLE_S):
                while True:
                    usage = await again.usage()
                    if usage["held"] == "0.000000000":
                        break
                    await asyncio.sleep(0.1)
        except TimeoutError:
            pytest.fail(f"the abandoned call was never settled: {usage}\n{again.tail()}")
        assert usage["spent"] == HOLD_STREAM
        (row,) = await _within(
            database.rows("SELECT count(*) AS n FROM core.attempts WHERE state = 'unknown'"),
            10,
            "reading the unknown attempt",
        )
        assert row["n"] == 1
    finally:
        await again.stop()
