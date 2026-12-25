"""What a workspace chose: a setting, the models it allows, and those it never wants."""

import uuid
from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any

import asyncpg
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from .access import MANAGES_PEOPLE, Access, Key, Person, missing
from .db import Database
from .errors import ApiError, invalid
from .gates import Needs, Rules, State, company, customer_refuses, how_far_back, reasons
from .ledger import Balance, ConnectionMemory
from .routing import Pin
from .value import DEFAULT, Setting

if TYPE_CHECKING:
    from .people import Wishes  # people.py imports this file.

type Card = Mapping[str, Any]
type Warnings = list[dict[str, str]]

MOST_ENTRIES = 200
FEWEST_MODELS = 2
SAME_PRICE = 1.5
"""If the dearest model costs at most this many times the cheapest, there is little to save."""

_WITH_BALANCE = (
    "SELECT w.cap_nanos, w.held_nanos, w.spent_nanos,"
    " p.setting, p.models, p.blocked, p.no_training, p.updated_at,"
    " k.limit_nanos, k.held_nanos AS key_held,"
    " CASE WHEN k.period_start < core.period_start(k.limit_period)"
    "  THEN 0 ELSE k.spent_nanos END AS key_spent,"
    " s.key AS session_key, s.model AS session_model,"
    " s.effort AS session_effort, s.task AS session_task,"
    " s.task_id AS session_task_id, s.connection_id AS session_connection_id,"
    " s.idle_seconds AS session_idle_seconds"
    " FROM core.workspaces w LEFT JOIN core.preferences p ON p.workspace_id = w.id"
    " LEFT JOIN core.api_keys k ON k.id = $2"
    " LEFT JOIN LATERAL ("
    "SELECT key, model, effort, task, task_id, connection_id,"
    " extract(epoch FROM now() - used_at)::float8 AS idle_seconds"
    " FROM core.sessions WHERE workspace_id = $1 AND cardinality($3::bytea[]) > 0"
    " AND key = ANY($3::bytea[])"
    " ORDER BY array_position($3::bytea[], key) LIMIT 1"
    ") s ON true"
    " WHERE w.id = $1"
)
"""The one question that reads a workspace's choices, its balance and its saved conversation."""


@dataclass(frozen=True)
class Preferences:
    setting: Setting = DEFAULT
    models: frozenset[str] = frozenset()
    """The list to choose from. Empty means any model."""
    blocked: frozenset[str] = frozenset()
    """Models never to use."""
    no_training: bool = False
    """Use only hosts that do not store prompts or train on them."""
    version: str | None = field(default=None, compare=False)
    """Which save this is. None if nothing was saved."""

    @property
    def limited(self) -> bool:
        return bool(self.models or self.blocked)

    @property
    def rules(self) -> Rules:
        return Rules(self.models, self.blocked, no_training=self.no_training)


def narrowed(chosen: Preferences, key: Key) -> Preferences:
    """What the workspace allows, kept to the models this key may use."""
    if not key.models:
        return chosen
    both = key.models & chosen.models if chosen.models else key.models
    if not both:  # An empty list would mean any model.
        message = "This key's models are not on the workspace's list, so it can use none."
        raise ApiError(403, "KEY_HAS_NO_MODEL", message)
    return replace(chosen, models=both)


def _read(row: asyncpg.Record) -> Preferences:
    return Preferences(
        row["setting"],
        frozenset(row["models"]),
        frozenset(row["blocked"]),
        row["no_training"],
        row["updated_at"].isoformat(),
    )


class PreferenceStore:
    def __init__(self, pool: Database) -> None:
        self._pool = pool

    async def get(
        self, workspace: str, conn: asyncpg.pool.PoolConnectionProxy | None = None
    ) -> Preferences:
        """The defaults if nothing was saved. Database errors are raised, never hidden.

        Give `conn` inside a transaction, which must not wait for a second connection.
        """
        row = await (conn or self._pool).fetchrow(
            "SELECT setting, models, blocked, no_training, updated_at"
            " FROM core.preferences WHERE workspace_id = $1",
            workspace,
        )
        return Preferences() if row is None else _read(row)

    async def with_balance(
        self, key: Key, sessions: Sequence[bytes] = ()
    ) -> tuple[Preferences, Balance, tuple[Pin, bytes] | None]:
        """Everything a choice of model needs, in one question to the database.

        The balance is the workspace's or the key's own, whichever has less left. `sessions`
        are the keys of the conversation to look for, in order; an empty list scans no
        sessions. The saved conversation, if found, comes with the key it was found under.
        """
        row = await self._pool.fetchrow(_WITH_BALANCE, key.workspace, key.id, list(sessions))
        if row is None:
            raise missing("workspace")
        chosen = Preferences() if row["setting"] is None else _read(row)
        balance = Balance(row["cap_nanos"], row["held_nanos"], row["spent_nanos"])
        if row["limit_nanos"] is not None:
            own = Balance(row["limit_nanos"], row["key_held"], row["key_spent"], True)
            balance = min(balance, own, key=lambda b: b.left_nanos)
        saved: tuple[Pin, bytes] | None = None
        if row["session_key"] is not None:
            saved = (
                Pin(
                    row["session_model"],
                    row["session_effort"],
                    row["session_task"],
                    row["session_idle_seconds"],
                    row["session_task_id"],
                    row["session_connection_id"],
                ),
                row["session_key"],
            )
        return chosen, balance, saved

    async def connection_for(
        self, workspace: str, sessions: Sequence[bytes]
    ) -> ConnectionMemory | None:
        """The conversation's connection memory for the first known key, if any.

        Another request's pending write is ignored as S0. The revision is kept so this
        request's own write can be a CAS update.
        """
        keys = list(sessions)
        if not keys:
            return None
        row = await self._pool.fetchrow(
            "SELECT key, connection_id, written_by_request, revision"
            " FROM core.session_connections"
            " WHERE workspace_id = $1 AND key = ANY($2::bytea[])"
            " ORDER BY array_position($2::bytea[], key) LIMIT 1",
            workspace,
            keys,
        )
        if row is None:
            return ConnectionMemory(key=keys[0], snapshotted=True, workspace=workspace)
        before = row["connection_id"] if row["written_by_request"] is None else None
        return ConnectionMemory(
            key=row["key"],
            before=before,
            snapshot_revision=int(row["revision"]),
            snapshotted=True,
            workspace=workspace,
        )

    @asynccontextmanager
    async def changing(self, workspace: str) -> AsyncIterator[asyncpg.pool.PoolConnectionProxy]:
        """A transaction in which nobody else can change what this workspace chose."""
        async with self._pool.acquire() as conn, conn.transaction():
            found = await conn.fetchval(
                "SELECT 1 FROM core.workspaces WHERE id = $1 FOR NO KEY UPDATE", workspace
            )
            if found is None:
                raise missing("workspace")
            yield conn

    async def save(
        self,
        workspace: str,
        chosen: Preferences,
        by: uuid.UUID | None = None,
        conn: asyncpg.pool.PoolConnectionProxy | None = None,
    ) -> str:
        """Replace everything saved before, and return the new version.

        Give `conn` to save inside its transaction.
        """
        try:
            saved = await (conn or self._pool).fetchval(
                "INSERT INTO core.preferences"
                " (workspace_id, setting, models, blocked, no_training, updated_by)"
                " VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT (workspace_id) DO UPDATE"
                " SET setting = excluded.setting, models = excluded.models,"
                " blocked = excluded.blocked, no_training = excluded.no_training,"
                " updated_by = excluded.updated_by, updated_at = now() RETURNING updated_at",
                workspace,
                chosen.setting,
                sorted(chosen.models),
                sorted(chosen.blocked),
                chosen.no_training,
                by,
            )
        except asyncpg.ForeignKeyViolationError as exc:
            raise missing("workspace") from exc
        return str(saved.isoformat())

    async def anyone_limits(self) -> bool:
        """Whether any workspace has a list or a block that has to be kept."""
        found = await self._pool.fetchval(
            "SELECT 1 FROM core.preferences"
            " WHERE cardinality(models) + cardinality(blocked) > 0 LIMIT 1"
        )
        return found is not None

    async def workspace_exists(self, workspace: str) -> bool:
        found = await self._pool.fetchval("SELECT 1 FROM core.workspaces WHERE id = $1", workspace)
        return found is not None


# --- What a choice leaves ---------------------------------------------------------------------


def usable(chosen: Preferences, cards: Iterable[Card], needs: Needs | None = None) -> list[Card]:
    """The models that could answer a small request, by the router's own rules."""
    wanted, state = needs or Needs(), State(today=datetime.now(UTC).date())
    rules = chosen.rules
    return [c for c in cards if how_far_back(reasons(c, wanted, rules, state)) is not None]


def check(
    chosen: Preferences,
    cards: Sequence[Card],
    others: frozenset[str] = frozenset(),
    saved: Preferences | None = None,
) -> Warnings:
    """Refuse a choice that cannot work. Returns warnings about one that can.

    `others` are further names that can be blocked. What was `saved` before may stay, even if it
    has left the catalog since.
    """
    before = saved or Preferences()
    for name, entries in (
        ("models", chosen.models),
        ("blocked", chosen.blocked),
    ):
        if len(entries) > MOST_ENTRIES:
            raise invalid(f"{name} can have at most {MOST_ENTRIES} entries.")
    models = _names(cards)
    _refuse_unknown(chosen.models - models - before.models)
    _refuse_unknown(chosen.blocked - models - others - before.blocked)
    left = usable(chosen, cards)
    different = _different(left)
    if chosen.limited and different < FEWEST_MODELS:
        raise invalid(
            f"Your choices leave {different} usable model{'' if different == 1 else 's'}."
            f" Leave at least {FEWEST_MODELS}, so there is a backup."
        )
    return _warnings(chosen, cards, left)


def _different(cards: Iterable[Card]) -> int:
    """One model sold in two ways, such as `x` and `x:free`, is no backup for itself."""
    return len({c["model_id"].split(":")[0] for c in cards})


def no_longer_available(
    chosen: Preferences, cards: Iterable[Card], others: frozenset[str] = frozenset()
) -> list[str]:
    """Saved models that have since left the catalog."""
    models = _names(cards)
    return sorted((chosen.models - models) | (chosen.blocked - models - others))


def _names(cards: Iterable[Card]) -> set[str]:
    return {c["model_id"] for c in cards}


def _refuse_unknown(unknown: frozenset[str]) -> None:
    if unknown:
        named = ", ".join(name[:100] for name in sorted(unknown)[:3])
        more = f" and {len(unknown) - 3} more" if len(unknown) > 3 else ""
        raise invalid(f"These models are not in the catalog: {named}{more}.")


def _overruled(chosen: Preferences) -> bool:
    """Whether a model on the list is also blocked, in any way it is sold."""
    only_blocked = Rules(blocked=chosen.blocked)
    return any(customer_refuses(model, only_blocked) is not None for model in chosen.models)


def _warnings(chosen: Preferences, cards: Iterable[Card], left: Sequence[Card]) -> Warnings:
    """`left` is what the choice leaves of `cards`."""
    if not chosen.limited:
        return []
    found: Warnings = []

    def warn(bad: bool, code: str, message: str) -> None:
        if bad:
            found.append({"code": code, "message": message})

    warn(
        _overruled(chosen),
        "LISTED_AND_BLOCKED",
        "A model on your list is also under never use. Never use wins.",
    )
    # Such a choice cannot be saved, but models can leave the catalog later.
    warn(
        (different := _different(left)) < FEWEST_MODELS,
        "TOO_FEW_MODELS",
        f"Your choices now leave {different} usable model{'' if different == 1 else 's'}.",
    )
    if not left:
        return found

    images, files = (Needs(reads=frozenset({"text", kind})) for kind in ("image", "file"))
    warn(not usable(chosen, left, images), "NO_IMAGES", "None of these models can read images.")
    warn(not usable(chosen, left, files), "NO_FILES", "None of these models can read files.")
    warn(
        not usable(chosen, left, Needs(tools=True)),
        "NO_TOOLS",
        "None of these models can use tools, which most agents need.",
    )
    warn(
        len({company(c["provider"]) for c in left}) == 1,
        "ONE_COMPANY",
        "Only one company's models remain, so an outage there stops everything.",
    )
    each = [c["price_usd_per_million"] for c in left]  # a usable model always has a price
    prices = [price["input"] + price["output"] for price in each]
    warn(
        max(prices) <= min(prices) * SAME_PRICE,
        "SIMILAR_PRICES",
        "These models all cost about the same, so there is little to save.",
    )
    return found


# --- Routes -----------------------------------------------------------------------------------


class Choice(BaseModel):
    """Everything a workspace chooses. Anything left out goes back to its default."""

    model_config = ConfigDict(extra="forbid")

    setting: Setting = DEFAULT
    models: list[str] = []
    blocked: list[str] = []
    no_training: bool = False
    version: str | None = None
    """The version this change started from, as shown. If given, a newer one is not overwritten."""

    def refuse_if_stale(self, saved: Preferences) -> None:
        if "version" in self.model_fields_set and self.version != saved.version:
            message = "Someone else has changed these settings since. Read them again first."
            raise ApiError(409, "CHANGED_MEANWHILE", message)

    @property
    def preferences(self) -> Preferences:
        return Preferences(
            self.setting,
            frozenset(self.models),
            frozenset(self.blocked),
            self.no_training,
        )


def _show(chosen: Preferences, cards: Sequence[Card], others: frozenset[str]) -> dict[str, Any]:
    left = usable(chosen, cards)
    return {
        "setting": chosen.setting,
        "models": sorted(chosen.models),
        "blocked": sorted(chosen.blocked),
        "no_training": chosen.no_training,
        "version": chosen.version,
        "models_left": _different(left),
        "warnings": _warnings(chosen, cards, left),
        "no_longer_available": no_longer_available(chosen, cards, others),
    }


def preference_routes(
    me: Callable[..., Any],
    access: Callable[[], Access],
    wishes: "Wishes",
) -> APIRouter:
    """`me` is the dependency function that finds the signed-in person."""
    from .people import _private, database  # here, so that people.py may import this file

    store, cards, others = wishes.store, wishes.cards, wishes.others

    routes = APIRouter(
        prefix="/v1/workspaces/{workspace}/routing", dependencies=[Depends(_private)]
    )
    Me = Annotated[Person, Depends(me)]

    @routes.get("")
    async def show(workspace: str, me: Me) -> dict[str, Any]:
        async with database():
            await access().workspace(me, workspace)
            chosen = await store().get(workspace)
        return _show(chosen, cards, others)

    @routes.put("")
    async def save(workspace: str, body: Choice, me: Me) -> dict[str, Any]:
        chosen = body.preferences
        async with database(), access().as_member(me, workspace, MANAGES_PEOPLE) as (conn, _):
            saved = await store().get(workspace, conn)
            body.refuse_if_stale(saved)
            check(chosen, cards, others, saved)
            version = await store().save(workspace, chosen, me.account_id, conn)
            chosen = replace(chosen, version=version)
        return _show(chosen, cards, others)

    return routes


def operator_preference_routes(
    operator: Callable[..., Any],
    wishes: "Wishes",
) -> APIRouter:
    """The same for the operator. `operator` is the dependency that refuses anyone else."""
    from .people import _private, database

    store, cards, others = wishes.store, wishes.cards, wishes.others
    routes = APIRouter(
        prefix="/v1/operator/workspaces/{workspace}/routing",
        dependencies=[Depends(operator), Depends(_private)],
    )

    async def must_exist(workspace: str) -> None:
        if not await store().workspace_exists(workspace):
            raise missing("workspace")

    @routes.get("")
    async def show(workspace: str) -> dict[str, Any]:
        async with database():
            await must_exist(workspace)
            chosen = await store().get(workspace)
        return _show(chosen, cards, others)

    @routes.put("")
    async def save(workspace: str, body: Choice) -> dict[str, Any]:
        chosen = body.preferences
        async with database(), store().changing(workspace) as conn:
            saved = await store().get(workspace, conn)
            body.refuse_if_stale(saved)
            check(chosen, cards, others, saved)
            version = await store().save(workspace, chosen, None, conn)
            chosen = replace(chosen, version=version)
        return _show(chosen, cards, others)

    return routes
