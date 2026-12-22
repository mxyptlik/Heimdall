"""Database pool and forward-only migrations, kept apart from the TypeScript tables."""

import hashlib
from pathlib import Path

import asyncpg

_PACKAGED = Path(__file__).parent / "migrations"
_SOURCE = Path(__file__).parents[2] / "migrations"
_LOCK = 7_203_114_902


async def connect(url: str) -> asyncpg.Pool:
    return await asyncpg.create_pool(url, min_size=1, max_size=10, timeout=5, command_timeout=10)


async def migrate(pool: asyncpg.Pool) -> None:
    directory = _PACKAGED if _PACKAGED.is_dir() else _SOURCE
    files = sorted(directory.glob("*.sql"))
    if not files:
        raise RuntimeError("no migrations found")
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _LOCK)
        await conn.execute("CREATE SCHEMA IF NOT EXISTS core")
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS core.migrations"
            " (name text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz DEFAULT now())"
        )
        applied = {
            r["name"]: r["sha256"] for r in await conn.fetch("SELECT * FROM core.migrations")
        }
        for file in files:
            sql = file.read_text(encoding="utf-8")
            digest = hashlib.sha256(sql.encode()).hexdigest()
            if file.name in applied:
                if applied[file.name] != digest:
                    raise RuntimeError(f"migration {file.name} changed after it was applied")
                continue
            await conn.execute(sql)
            await conn.execute(
                "INSERT INTO core.migrations (name, sha256) VALUES ($1, $2)", file.name, digest
            )
