"""Quick checks for mistakes that have already bitten. See docs/builder-checklist.md."""

import ast
import asyncio
import hashlib
import importlib
import pkgutil
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import asyncpg
import pytest

import heimdall_api
from heimdall_api import db, logs, usage
from heimdall_api.errors import ApiError

from .conftest import new_database

SRC = Path(heimdall_api.__file__).parent
MIGRATIONS = Path(__file__).parents[1] / "migrations"

# --- Migrations: no rewrite, backfill or scan of a table that already holds rows -----------------

SHIPPED = 40
"""Migrations up to this number are applied somewhere and may not change."""
_NAME = r"(?:IF (?:NOT )?EXISTS )?(?:ONLY )?([\w.]+)"
_HEAVY = {
    "rows are changed": rf"\b(?:UPDATE|DELETE FROM) {_NAME}",
    "rows are copied": rf"\bINSERT INTO [\w.]+[^;]*?\bSELECT\b[^;]*?\bFROM {_NAME}",
    "an index is built while writes wait": rf"\bCREATE (?:UNIQUE )?INDEX\b[^;]*?\bON {_NAME}",
    "the table is read or rewritten under a lock": (
        rf"\bALTER TABLE {_NAME}[^;]*?(?:\bTYPE\b|\bSET NOT NULL\b|\bSTORED\b"
        r"|\bADD (?:CONSTRAINT [^;]*?)?(?:CHECK|UNIQUE|PRIMARY KEY|FOREIGN KEY)\b(?![^;]*NOT VALID)"
        r"|\bADD COLUMN [^,;]*?\b(?:REFERENCES|CHECK|UNIQUE)\b"
        r"|\bDEFAULT [^,;]*?\b"
        r"(?:gen_random_uuid|uuid_generate_v4|random|clock_timestamp|nextval)\()"
    ),
}


def heavy_statements(sql: str) -> list[str]:
    """What in a migration would hold up running servers on a large database.

    A statement preceded by `-- large-table-ok: <why>` is left alone.
    """
    # A function's body runs later, not while migrating. A DO block runs now.
    sql = re.sub(r"(?is)\bAS\s+\$(\w*)\$.*?\$\1\$", "AS ''", sql)
    allowed = re.compile(r"(?i)--\s*large-table-ok:\s*\S")
    made = set(re.findall(rf"(?i)\bCREATE TABLE {_NAME}", sql))
    found = []
    for statement in sql.split(";"):
        if allowed.search(statement):
            continue
        code = " ".join(re.sub(r"--[^\n]*", "", statement).split())
        code = re.sub(r"(?i)\bON (?:DELETE|UPDATE) (?:CASCADE|SET NULL|RESTRICT)", "", code)
        code = re.sub(r"(?i)\b(?:BEFORE|AFTER|OR|FOR) UPDATE\b|\bDO UPDATE\b", "", code)
        for why, pattern in _HEAVY.items():
            for table in re.findall(f"(?i){pattern}", code):
                if table not in made:
                    found.append(f"{why}: {table}")
    return found


def test_new_migrations_do_not_hold_up_a_large_database() -> None:
    newer = [f for f in sorted(MIGRATIONS.glob("*.sql")) if int(f.name[:4]) > SHIPPED]
    found = {f.name: heavy_statements(f.read_text()) for f in newer}
    assert not {name: why for name, why in found.items() if why}


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE core.sessions SET a = 1;",
        "WITH t AS (SELECT 1) UPDATE core.requests r SET a = 1 FROM t;",
        "DO $$ BEGIN UPDATE core.attempts SET a = 1; END $$;",
        "INSERT INTO core.x (a) SELECT a FROM core.requests;",
        "CREATE INDEX i ON core.requests (a);",
        "ALTER TABLE core.requests ALTER COLUMN a TYPE text;",
        "ALTER TABLE core.requests ALTER COLUMN a SET NOT NULL;",
        "ALTER TABLE core.requests ADD CONSTRAINT c CHECK (a > 0);",
        "ALTER TABLE core.requests ADD COLUMN a uuid NOT NULL DEFAULT gen_random_uuid();",
    ],
)
def test_the_migration_check_sees_heavy_statements(sql: str) -> None:
    assert heavy_statements(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "ALTER TABLE core.requests ADD COLUMN a text, ADD COLUMN b boolean NOT NULL DEFAULT false;",
        "CREATE TABLE core.n (a int REFERENCES core.requests ON DELETE CASCADE);"
        " CREATE INDEX i ON core.n (a);",
        "CREATE FUNCTION f() RETURNS void LANGUAGE sql AS $$ UPDATE core.requests SET a = 1 $$;",
        "CREATE TRIGGER t BEFORE UPDATE ON core.requests FOR EACH ROW EXECUTE FUNCTION f();",
        "-- large-table-ok: the table has one row\nUPDATE core.judge_server_budget SET a = 1;",
    ],
)
def test_the_migration_check_allows_cheap_statements(sql: str) -> None:
    assert not heavy_statements(sql)


# --- Patterns: every one stays linear on hostile text --------------------------------------------


def _patterns() -> Iterator[re.Pattern[Any]]:
    """Every compiled pattern a module keeps, and every literal one passed to `re`."""
    seen: set[Any] = set()  # The compiled ones come first, with their flags.

    def new(pattern: re.Pattern[Any]) -> Iterator[re.Pattern[Any]]:
        if pattern.pattern not in seen:
            seen.add(pattern.pattern)
            yield pattern

    for found in pkgutil.walk_packages(heimdall_api.__path__, "heimdall_api."):
        if found.name.endswith("__main__"):
            continue
        for value in list(vars(importlib.import_module(found.name)).values()):
            for each in value if isinstance(value, (tuple, list)) else [value]:
                if isinstance(each, re.Pattern):
                    yield from new(each)
    for file in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "re"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str | bytes)
            ):
                yield from new(re.compile(node.args[0].value))


_UNITS = (
    "a", "A", "1", "0", " ", "\t", "\n", "-", ".", "_", "/", ":", "=", "+", '"', "'", "\\",
    "@", "<", "(", "{", "[", ",", "a-", "a.", "a ", "1.", "-1", "a1", "Aa", "aB", "x@", "@a.",
    "://", '"a\\', "\r\n", ". ", " =",
)  # fmt: skip


def _ways(pattern: re.Pattern[Any]) -> list[str]:
    """How the code applies a pattern. One only ever tried at a given place is tried that way."""
    texts = [file.read_text() for file in SRC.rglob("*.py")]
    names = set()
    for found in pkgutil.walk_packages(heimdall_api.__path__, "heimdall_api."):
        if not found.name.endswith("__main__"):
            module = importlib.import_module(found.name)
            names |= {name for name, value in vars(module).items() if value is pattern}
    used = {m for name in names for text in texts for m in re.findall(rf"\b{name}\.(\w+)\(", text)}
    return sorted(used) if used and used <= {"match", "fullmatch"} else ["finditer"]


def _hostile(pattern: str) -> Iterator[str]:
    words = set(re.findall(r"[A-Za-z]{2,}", pattern))
    yield from (*_UNITS, *words, *(f"{w} " for w in words), *(f"{w}-1" for w in words))
    for word in sorted(words)[:40]:  # A start that matches, then a long run of one thing.
        for filler in (" ", "a", "1", "-", "a.", '"'):
            yield f"{word}\0{filler}"


def test_every_pattern_is_linear_on_hostile_text() -> None:
    size, slow = 20_000, []
    found = list(_patterns())
    assert len(found) > 40
    for pattern in found:
        raw = isinstance(pattern.pattern, bytes)
        source = pattern.pattern.decode("latin-1") if raw else pattern.pattern
        ways = _ways(pattern)
        for unit in _hostile(source):
            start, filler = unit.split("\0") if "\0" in unit else ("", unit)
            text = start + " " * bool(start) + filler * (size // len(filler)) + "!"
            value: Any = text.encode() if raw else text
            began = time.thread_time()  # Processor time: a busy machine does not count.
            for way in ways:
                if way == "finditer":
                    for _ in pattern.finditer(value):
                        pass
                else:
                    getattr(pattern, way)(value)
            # Linear work takes milliseconds here; quadratic work takes seconds.
            if time.thread_time() - began > 0.25:
                slow.append((source, unit))
                break
    assert not slow


# --- Heavy reads: they wait their turn, so the pool stays free for model requests ----------------


class Pool:
    """Stands in for asyncpg's pool and counts the connections in use."""

    def __init__(self) -> None:
        self.busy = self.most = 0
        self.free = asyncio.Event()

    def acquire(self, **_: Any) -> "Pool":
        return self

    async def __aenter__(self) -> "Pool":
        self.busy += 1
        self.most = max(self.most, self.busy)
        return self

    async def __aexit__(self, *_: object) -> None:
        self.busy -= 1

    async def fetch(self, *_: object) -> list[Any]:
        await self.free.wait()
        return []


def reading(pool: db.Database, what: str, workspace: str) -> Any:
    if what == "log":
        return logs.read_log(pool, workspace, logs.Filter(limit=1))
    return usage.read_usage(pool, workspace, "week", "model")


@pytest.mark.parametrize("what", ["log", "usage"])
@pytest.mark.parametrize(("workspaces", "most"), [(1, 2), (20, 4)])
async def test_heavy_reads_do_not_use_up_the_pool(what: str, workspaces: int, most: int) -> None:
    pool = Pool()
    database = db.Database(cast(asyncpg.Pool, pool))
    asked = [
        asyncio.create_task(reading(database, what, f"ws-{n % workspaces}")) for n in range(40)
    ]
    for _ in range(100):
        await asyncio.sleep(0)
    held = pool.most
    pool.free.set()
    await asyncio.gather(*asked, return_exceptions=True)  # An empty usage answer cannot be shown.
    assert held == most and pool.busy == 0
    assert not database._heavy_of


async def test_a_heavy_read_that_cannot_start_says_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db, "HEAVY_WAIT_S", 0.01)
    database = db.Database(cast(asyncpg.Pool, Pool()))
    async with database.heavy("ws"), database.heavy("ws"):
        with pytest.raises(ApiError) as found:
            async with database.heavy("ws"):
                pass
    assert found.value.status == 429 and found.value.retry_after
    async with database.heavy("ws"), database.heavy("ws"):
        pass


GETS = {
    # Lists and totals over many rows. Each must take a turn: `heavy`, or evidence's own `Limit`.
    "evidence.py /v1/workspaces/{workspace}/evidence": "Limit",
    "logs.py ": "heavy",
    "logs.py /csv": "heavy",
    "logs.py /models": "heavy",
    "logs.py /v1/requests": "heavy",
    "usage.py /v1/workspaces/{workspace}/usage": "heavy",
    "usage.py /v1/usage/history": "heavy",
    # A few rows found by index, or nothing from the database.
    **dict.fromkeys(
        (
            "app.py /healthz",
            "app.py /readyz",
            "app.py /v1/usage",
            "app.py /v1/models",
            "app.py /v1/requests/{request_id}",
            "app.py /v1/requests/{request_id}/tasks",
            "app.py /auth/options",
            "connection_routes.py ",
            "judge.py ",
            "people.py ",
            "connection_routes.py /usage",
            "keys.py /keys",
            "keys.py /keys/options",
            "keys.py /key-events",
            "logs.py /{request_id}",
            "model_list.py /v1/catalog",
            "model_tree.py /v1/catalog/tree",
            "people.py /auth/sign-in",
            "people.py /auth/callback",
            "people.py /auth/me",
            "people.py /v1/workspaces/{workspace}",
            "people.py /v1/workspaces/{workspace}/members",
            "preferences.py ",
            "preferences.py /options",
            "preferences.py /reader",
            "workspace_models.py /v1/workspaces/{workspace}/models",
        ),
        "light",
    ),
}


def test_every_read_route_says_whether_it_is_heavy() -> None:
    """A new GET route fails here until it is listed: heavy ones must take a turn."""
    found = {
        f"{file.name} {path}"
        for file in SRC.rglob("*.py")
        for path in re.findall(r'@(?:app|routes)\.get\(\s*"([^"]*)"', file.read_text())
    }
    assert found - set(GETS) == set(), "say whether each is heavy"


# --- Stored answers: read back in one place, which checks whose they are -------------------------


def test_a_stored_answer_is_read_in_one_place_only() -> None:
    selected = re.compile(r"SELECT[^;]*?\bresponse\b(?!_)[^;]*?FROM core\.requests")
    found = []
    for file in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found += [file.name] * bool(selected.search(node.value))
    assert found == ["ledger.py"]


# --- Migrations over an old schema that holds rows ------------------------------------------------

OLD = 32
_SEED = """
INSERT INTO core.workspaces (id, cap_nanos) VALUES ('ws', 0);
INSERT INTO core.requests (id, workspace_id, body_hash, requested_model, state)
  SELECT md5(n::text)::uuid, 'ws', '', 'm', 'succeeded' FROM generate_series(1, 500) n;
INSERT INTO core.attempts (id, request_id, workspace_id, model, state, held_nanos,
    lease_expires_at)
  SELECT md5('a' || n)::uuid, md5(n::text)::uuid, 'ws', 'm', 'settled', 1, now()
  FROM generate_series(1, 500) n;
"""
# The file each large table is stored in, and the transactions that last wrote its rows.
_WRITTEN = " UNION ALL ".join(
    f"SELECT '{t}', pg_relation_filenode('core.{t}'),"
    f" (SELECT array_agg(DISTINCT xmin::text) FROM core.{t})"
    for t in ("requests", "attempts")
)


async def test_later_migrations_leave_the_rows_of_an_old_database_alone() -> None:
    """No timing: a rewrite changes the table's file, and a backfill changes who wrote a row."""
    async with new_database() as database:
        pool = await db.connect(database.url)
        try:
            await pool.execute(
                "CREATE SCHEMA core; CREATE TABLE core.migrations (name text PRIMARY KEY,"
                " sha256 text NOT NULL, applied_at timestamptz DEFAULT now())"
            )
            for file in sorted(MIGRATIONS.glob("*.sql")):
                if int(file.name[:4]) <= OLD:
                    sql = file.read_text(encoding="utf-8")
                    await pool.execute(sql)
                    await pool.execute(
                        "INSERT INTO core.migrations (name, sha256) VALUES ($1, $2)",
                        file.name,
                        hashlib.sha256(sql.encode()).hexdigest(),
                    )
            await pool.execute(_SEED)
            before = [tuple(r) for r in await pool.fetch(_WRITTEN)]
            await db.migrate(pool)
            assert [tuple(r) for r in await pool.fetch(_WRITTEN)] == before
        finally:
            await pool.close()


# --- A provider's words are quoted in one place, which removes what is private -------------------


def test_only_the_refusal_module_quotes_a_provider() -> None:
    quoting = re.compile(r"\{(?:exc|refused)\.(?:reason|body)\b")
    found = [path.name for path in SRC.rglob("*.py") if quoting.search(path.read_text())]
    assert found == []


# --- Provider and database errors each go through one place --------------------------------------

_PROVIDER_ERROR_PLACES = {
    # Classification and records only: nothing of the text reaches a caller.
    "app.py:observe_refusal",
    "plan_routes.py:record_provider_refusal",
    "judge.py:_send",  # Heimdall's own calls, not the caller's.
    "reader.py:_work",
    "_common.py:read_entries",  # not a provider refusal: why an entry of a list was skipped
    # The one function, its helpers, the two ways into it, and the backup's log line.
    "calls.py:_provider_error",
    "calls.py:_key_refused",
    "calls.py:_wants_money",
    "calls.py:_model_refused",
    "calls.py:_in_its_place",
    "calls.py:_logged_why",
    "calls.py:_whole",
    "calls.py:_open_stream",
    "calls.py:_pump",
    "calls.py:_fall_back",
    "calls.py:_one_host_refused",  # Reads who refused; nothing of it is passed on.
    "calls.py:_quoted",
}


def _provider_error_places() -> set[str]:
    found: set[str] = set()

    def walk(node: ast.AST, name: str, file: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            name = node.name
        touches = (
            isinstance(node, ast.Attribute)
            and node.attr in ("reason", "body")
            and isinstance(node.value, ast.Name)
            and node.value.id in ("exc", "refused")
        )
        touches |= isinstance(node, ast.Call) and (
            getattr(node.func, "attr", getattr(node.func, "id", ""))
            in ("said_by", "message_in", "error_event")
        )
        touches |= (
            isinstance(node, ast.ExceptHandler)
            and node.type is not None
            and "ProviderRefused" in ast.dump(node.type)
            and node.name is not None
        )
        if touches:
            found.add(f"{file}:{name}")
        for child in ast.iter_child_nodes(node):
            walk(child, name, file)

    for path in SRC.rglob("*.py"):
        if path.name != "refusal.py":
            walk(ast.parse(path.read_text()), "", path.name)
    return found


def test_a_new_place_that_could_relay_a_provider_error_is_noticed() -> None:
    """Send the error through `calls._provider_error`, or say here why it reaches no caller."""
    assert _provider_error_places() == _PROVIDER_ERROR_PLACES


# Files that may name the database library's own errors: each handles one precise case.
_NAMES_DATABASE_ERRORS = {
    "db.py",
    "app.py",
    "connections.py",
    "ledger.py",
    "people.py",
    "plan_usage.py",
    "preferences.py",
    "workspace_lists.py",
}


def test_what_counts_as_the_database_failing_is_said_once() -> None:
    """Use `db.DB_ERRORS` and `db.busy_reply`; only `db.connect` may open a connection."""
    named, replies, opened = set(), set(), set()
    for path in SRC.rglob("*.py"):
        text = path.read_text()
        if re.search(r"asyncpg\.(exceptions\.)?\w*(Error|Exception)\b", text):
            named.add(path.name)
        if re.search(r"503,\s*\"(DATABASE|LEDGER)_UNAVAILABLE", text):
            replies.add(path.name)
        if re.search(r"asyncpg\.(connect|create_pool)\(", text):
            opened.add(path.name)
    assert named - _NAMES_DATABASE_ERRORS == set()
    assert replies == set()
    assert opened == {"db.py"}


# --- Clean-ups on a timer work a batch at a time -------------------------------------------------


def test_every_timed_clean_up_is_bounded() -> None:
    """An unbounded change of a large backlog runs out of time and rolls back for ever."""
    timed = {"sweep", "tidy", "erase_deleted"}
    seen, unbounded = set(), []
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.AsyncFunctionDef) or node.name not in timed:
                continue
            seen.add(node.name)
            for text in ast.walk(node):
                if (
                    isinstance(text, ast.Constant)
                    and isinstance(text.value, str)
                    and re.match(r"(DELETE FROM|UPDATE) core\.", text.value)
                    and "LIMIT " not in text.value
                ):
                    unbounded.append(f"{path.name}:{node.name}: {text.value[:60]}")
    assert seen == timed and unbounded == []


# --- A request never holds one database connection while it waits for another -------------------

_HOLDS = ("as_member(", ".acquire(")


def _second_connections(source: str) -> list[str]:
    """Awaited calls inside a block that holds a connection which are not given that one."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.AsyncWith):
            continue
        entered = [ast.unparse(item.context_expr) for item in node.items]
        if not any(mark in text or text == "member" for text in entered for mark in _HOLDS):
            continue
        for part in node.body:
            for waited in ast.walk(part):
                if not (isinstance(waited, ast.Await) and isinstance(waited.value, ast.Call)):
                    continue
                call = waited.value
                given = [ast.unparse(a) for a in (*call.args, *(k.value for k in call.keywords))]
                name = ast.unparse(call.func)
                on_it = name.startswith(("conn.", "connection.", "runner."))
                if not (on_it or "conn" in given or name == "apply"):
                    found.append(name)
    return found


def test_no_block_holding_a_database_connection_waits_for_a_second_one() -> None:
    found = {
        f"{path.name}:{name}"
        for path in SRC.rglob("*.py")
        for name in _second_connections(path.read_text())
    }
    assert found == set(), "pass conn= on: enough callers at once empty the pool and all wait"


def test_only_the_model_catalog_may_be_stored_by_a_cache() -> None:
    """The guard adds `no-store` only where a reply names nothing else, so read every naming."""
    said = re.compile(r"""["']Cache-Control["']\]?\s*[:=,]\s*["']([^"']*)["']""")
    found = {
        (path.name, value) for path in SRC.rglob("*.py") for value in said.findall(path.read_text())
    }
    assert {(name, value) for name, value in found if value != "no-store"} == {
        ("model_list.py", "public, max-age=300")
    }
