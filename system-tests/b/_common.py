"""Helpers for the files in this folder. Running it alone does nothing."""

import asyncio
import atexit
import io
import json
import shutil
import subprocess
import sys
import tarfile
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import (  # noqa: E402,F401
    API, API_KEY, CATALOG_MODEL, CHAT, MODEL, OPERATOR_KEY, PATHS, ROOT, Skip, Suite, Workspace,
    body_for, run, text_stream,
)

import asyncpg  # noqa: E402

GPT = "openai/gpt-5"
PRICES = {GPT: ("1", "2")}


async def pooled(t):
    """One server for the file using the small model table, so `test/model` exists."""
    found = getattr(t, "_pooled", None)
    if found is None or found.process.poll() is not None:
        found = await t.start(pool_file=True)
        t._servers.remove(found)  # kept for the whole file
        atexit.register(found.process.kill)
        t._pooled = found
    return found


async def pw(t, cap="1", **limits):
    """A workspace on the pooled server."""
    return await t.workspace(await pooled(t), cap=cap, **limits)


def code(reply):
    try:
        return reply.json()["error"]["code"]
    except Exception:  # noqa: BLE001
        return None


def expect(reply, status, error=None):
    assert reply.status_code == status, f"{reply.status_code} {reply.text[:300]}"
    if error:
        assert code(reply) == error, f"{code(reply)} {reply.text[:300]}"
    return reply


async def person(t, w, role, email=None):
    """Invite someone to the workspace and sign them in: (browser, member id, email)."""
    email = email or f"{role}-{uuid.uuid4().hex[:8]}@gmail.com"  # made up
    expect(await w.owner.post(w.url("/invitations"), json={"email": email, "role": role}), 201)
    who = await t.sign_in(w.server, email)
    return who, (await who.get("/auth/me")).json()["id"], email


async def wait(check, seconds=10, what="condition"):
    for _ in range(int(seconds * 20)):
        found = check()
        if asyncio.iscoroutine(found):
            found = await found
        if found:
            return found
        await asyncio.sleep(0.05)
    raise AssertionError(f"never happened: {what}")


def paused_stream(gate, fmt="chat"):
    """A script that sends the first text, waits for `gate`, then ends."""
    events = text_stream(fmt)
    middle = next(i for i, e in enumerate(events) if b"hello" in e) + 1
    return lambda *_: [*events[:middle], gate, *events[middle:]]


def stream(w, key=None, model=MODEL, headers=None, **extra):
    """An open streamed chat call, as an async context manager."""
    return w.server.client.stream(
        "POST",
        PATHS["chat"],
        json=body_for("chat", model, stream=True, **extra),
        headers={"Authorization": f"Bearer {key or w.key}", **(headers or {})},
    )


@asynccontextmanager
async def fresh_database(t):
    """Another empty database, dropped afterwards."""
    admin = await asyncpg.connect(os.environ["TEST_DATABASE_URL"])
    name = f"heimdall_system_{uuid.uuid4().hex[:12]}"
    await admin.execute(f'CREATE DATABASE "{name}"')
    try:
        yield urlunsplit(urlsplit(t.database_url)._replace(path=f"/{name}"))
    finally:
        await t._tidy()
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.close()


async def rows(url, query, *args):
    conn = await asyncpg.connect(url)
    try:
        return list(await conn.fetch(query, *args))
    finally:
        await conn.close()


def old_code(t):
    """PYTHONPATH for the previous version (OLD_REF, else the integration branch)."""
    ref = os.environ.get("OLD_REF", "origin/task/t3-integration")
    found = subprocess.run(
        ["git", "archive", ref, "apps/api/src", "apps/api/migrations"],
        cwd=ROOT, capture_output=True,
    )
    if found.returncode:
        raise Skip(f"previous version {ref} is not available; set OLD_REF")
    folder = t.folder / "old"
    shutil.rmtree(folder, ignore_errors=True)
    with tarfile.open(fileobj=io.BytesIO(found.stdout)) as tar:
        tar.extractall(folder, filter="data")
    patch = ROOT / "system-tests" / "lib" / "patch"
    return os.pathsep.join([str(patch), str(folder / "apps" / "api" / "src")])
