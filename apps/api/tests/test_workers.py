"""Task D: several worker processes share one port and one ledger."""

import asyncio
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from contextlib import suppress
from pathlib import Path
from typing import Any

import httpx
import pytest

from heimdall_api.config import ConfigError, load_settings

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
from .test_step4 import address

GOOD_ENV = {
    "HEIMDALL_DATABASE_URL": "postgresql://u:pass@db.example/x",
    "HEIMDALL_API_KEY": "k" * 32,
    "OPENROUTER_API_KEY": "provider-secret",
    "HEIMDALL_WORKSPACE_ID": "ws",
    "HEIMDALL_CAP_USD": "1",
}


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

    def worker_pids(self) -> list[int]:
        found = re.findall(r"Started server process \[(\d+)\]", self.text())
        return sorted({int(pid) for pid in found})

    def all_pids(self) -> list[int]:
        return sorted({self.process.pid, *self.worker_pids()})

    async def chat(
        self, key: str | None = None, body: dict[str, Any] | None = None
    ) -> httpx.Response:
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        content = json.dumps(body or CHAT)
        return await self.client.post("/v1/chat/completions", content=content, headers=headers)

    async def usage(self) -> dict[str, str]:
        reply = await self.client.get("/v1/usage")
        assert reply.status_code == 200, reply.text
        data: dict[str, str] = reply.json()
        return data

    async def settled(self, spent: str, seconds: float = 12) -> None:
        usage = {}
        for _ in range(int(seconds * 10)):
            usage = await self.usage()
            if (usage["held"], usage["spent"]) == ("0.000000000", spent):
                return
            await asyncio.sleep(0.1)
        pytest.fail(f"never settled at {spent}: {usage}")

    async def stop(self) -> list[int]:
        """Stop the server as a shutdown signal does. Returns pids still alive afterwards."""
        if self.process.poll() is None:
            if sys.platform == "win32":
                self.process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                self.process.terminate()
            with suppress(subprocess.TimeoutExpired):
                await asyncio.to_thread(self.process.wait, 30)
        pids = self.all_pids()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and any(_alive(pid) for pid in pids):
            await asyncio.sleep(0.1)
        left = [pid for pid in pids if _alive(pid)]
        # Leave nothing behind, even if a check after this fails.
        for pid in set(self.all_pids()) | set(pids):
            if _alive(pid):
                with suppress(OSError):
                    os.kill(pid, signal.SIGTERM)
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait()
        if not self.client.is_closed:
            await self.client.aclose()
        return left

    async def crash(self) -> None:
        """Kill every process at once, as a power cut would."""
        hard = signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM
        with suppress(OSError):
            os.kill(self.process.pid, hard)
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
            await self.client.aclose()


async def start_workers(
    folder: Path,
    database: Database,
    upstream: Upstream,
    workspace: str,
    extra: dict[str, str] | None = None,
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
        "HEIMDALL_WORKERS": "2",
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
    )
    log.close()
    client = httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}",
        headers={"Authorization": f"Bearer {key}"},
        timeout=60,
        limits=httpx.Limits(max_connections=300),
    )
    server = Workers(client, process, log_path)
    for _ in range(600):
        if process.poll() is not None:
            await client.aclose()
            pytest.fail(log_path.read_text(errors="replace"))
        if len(server.worker_pids()) >= 2:
            try:
                reply = await client.get("/healthz")
                if reply.status_code == 200:
                    return server
            except httpx.TransportError:
                pass
        await asyncio.sleep(0.1)
    await server.stop()
    pytest.fail("workers did not start")


def test_workers_setting_defaults_to_one() -> None:
    assert load_settings(GOOD_ENV).workers == 1


@pytest.mark.parametrize("value", ["1", "2", "64"])
def test_workers_setting_is_read(value: str) -> None:
    assert load_settings(GOOD_ENV | {"HEIMDALL_WORKERS": value}).workers == int(value)


@pytest.mark.parametrize("value", ["0", "65", "-1", "1.5", "many", ""])
def test_bad_workers_setting_is_refused(value: str) -> None:
    with pytest.raises(ConfigError, match="HEIMDALL_WORKERS"):
        load_settings(GOOD_ENV | {"HEIMDALL_WORKERS": value})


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
        rows = await database.rows(
            "SELECT state, count(*) AS n, sum(cost_nanos) AS cost FROM core.attempts GROUP BY state"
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
        codes = [reply.status_code for reply in replies]
        assert (codes.count(200), codes.count(402)) == (10, 190), set(codes)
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
        assert (await server.client.get("/healthz")).status_code == 200
        assert all(_alive(pid) for pid in [parent, *workers])
        left = await server.stop()
        assert left == []
        assert not any(_alive(pid) for pid in [parent, *workers])
    finally:
        await server.stop()


@pytest.mark.own_database
async def test_every_worker_hides_sign_in_codes_in_the_log(
    tmp_path: Path, database: Database, upstream: Upstream, google: Google
) -> None:
    workspace = f"w-{uuid.uuid4().hex[:8]}"
    server = await start_workers(tmp_path, database, upstream, workspace)
    try:
        email = address("worker")
        made = await server.client.post(
            "/v1/operator/workspaces",
            json={"name": "Workers", "owner_email": email, "cap_usd": "1"},
            headers={"Authorization": f"Bearer {OPERATOR_KEY}"},
        )
        assert made.status_code == 201, made.text
        site = str(server.client.base_url).rstrip("/")
        async with httpx.AsyncClient(
            base_url=site, headers={"Origin": site}, timeout=30
        ) as visitor:
            begun = await visitor.get("/auth/sign-in", params={"return_to": "/"})
            assert begun.status_code == 303, begun.text
            state, code = google.approve(begun.headers["location"], email)
            reply = await visitor.get("/auth/callback", params={"state": state, "code": code})
            assert reply.status_code == 303, reply.text
        secrets = [state, code]

        async def probe(n: int) -> None:
            secret = f"never-log-this-code-{n}"
            secrets.append(secret)
            asked = await server.client.get(
                "/healthz",
                params={"state": "never-log-this-state", "code": secret},
                headers={"Connection": "close"},
            )
            assert asked.status_code == 200

        await asyncio.gather(*(probe(n) for n in range(100)))
        for _ in range(50):
            log = server.text()
            if log.count("/healthz") >= 2:
                break
            await asyncio.sleep(0.1)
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
    upstream.delay = 5
    upstream.headers = {"x-generation-id": "gen-workers-1"}
    server = await start_workers(tmp_path, database, upstream, workspace)
    call: asyncio.Task[httpx.Response] | None = None
    try:
        call = asyncio.create_task(server.chat())
        for _ in range(100):
            if upstream.calls:
                break
            await asyncio.sleep(0.05)
        assert upstream.calls
        for _ in range(100):
            (known,) = await database.rows(
                "SELECT count(*) AS n FROM core.attempts"
                " WHERE provider_request_id = 'gen-workers-1'"
            )
            if known["n"] == 1:
                break
            await asyncio.sleep(0.05)
        await server.crash()
    finally:
        if call is not None:
            with suppress(httpx.HTTPError, OSError):
                await call
        await server.stop()
    await database.rows("UPDATE core.attempts SET lease_expires_at = now()")
    again = await start_workers(tmp_path, database, upstream, workspace)
    try:
        for _ in range(150):
            usage = await again.usage()
            if usage["held"] == "0.000000000":
                break
            await asyncio.sleep(0.1)
        assert usage["spent"] == HOLD
        (row,) = await database.rows(
            "SELECT count(*) AS n FROM core.attempts WHERE state = 'unknown'"
        )
        assert row["n"] == 1
    finally:
        await again.stop()
