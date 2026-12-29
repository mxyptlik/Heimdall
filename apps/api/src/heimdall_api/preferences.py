"""What a workspace chose: a setting, the models it allows, and those it never wants."""

import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from .access import MANAGES_PEOPLE, Access, Key, Person, missing
from .connection_policy import (
    ConnectionMode,
    ConnectionPolicy,
    ConnectionTarget,
    ConnectionTargetError,
    connection_target_choices,
    parse_targets,
    public_groups_for,
    public_providers_for,
    read_targets,
    validate_workspace_policy,
)
from .db import Database
from .errors import ApiError, invalid
from .gates import Needs, Rules, State, company, customer_refuses, how_far_back, reasons
from .ledger import Balance, ConnectionMemory
from .model_identity import canonical_model_id
from .model_tree import ModelTreeError, build_tree, expand_selection, parent_warnings
from .routing import Pin
from .value import DEFAULT, Setting
from .workspace_models import own_cards

log = logging.getLogger("heimdall")

_NEVER_SAVED = datetime(1970, 1, 1, tzinfo=UTC)
"""The `updated_at` of a row made only to hold the decision model: nothing else was saved yet.

Its version is shown as this time, not as None, because older servers on the same database
show and compare it that way. Saving from before the row was made, with None, is not stale.
"""

OFF = "off"
"""What a workspace saves to have no decision model read its requests."""

if TYPE_CHECKING:
    from .people import Wishes  # people.py imports this file.
    from .reader import Readers  # reader.py imports modules that import this file.

type Card = Mapping[str, Any]
type Warnings = list[dict[str, str]]
ModelMode = Literal["auto", "only", "pinned"]

MOST_ENTRIES = 200
FEWEST_MODELS = 2
SAME_PRICE = 1.5
"""If the dearest model costs at most this many times the cheapest, there is little to save."""

_WITH_BALANCE = (
    "SELECT w.cap_nanos, w.held_nanos - w.own_held_nanos AS held_nanos,"
    " w.spent_nanos - w.own_spent_nanos AS spent_nanos,"
    " w.own_cap_nanos, w.own_held_nanos,"
    " w.own_spent_nanos - w.own_covered_nanos AS own_counted_nanos,"
    # Looked for only while own keys are counted apart.
    " CASE WHEN $4::boolean THEN EXISTS (SELECT 1 FROM core.connections c"
    "  WHERE c.workspace_id = w.id) END AS connected,"
    " p.setting, p.models, p.blocked, p.no_training, p.pinned_model,"
    " p.connection_mode, p.connection_targets, p.task_reader,"
    " p.judge_model, p.judge_host, p.updated_at,"
    " k.limit_nanos, k.held_nanos AS key_held,"
    " CASE WHEN k.period_start < core.period_start(k.limit_period)"
    "  THEN 0 ELSE greatest(0, k.spent_nanos - core.covered_of_key(k.id)) END AS key_spent,"
    " s.key AS session_key, s.model AS session_model,"
    " s.effort AS session_effort, s.task AS session_task,"
    " s.task_id AS session_task_id, s.connection_id AS session_connection_id,"
    " s.idle_seconds AS session_idle_seconds"
    " FROM core.workspaces w LEFT JOIN core.preferences p ON p.workspace_id = w.id"
    " LEFT JOIN core.api_keys k ON k.id = $2"
    " LEFT JOIN LATERAL ("
    "SELECT key,"
    " CASE WHEN written_by_request IS NOT NULL THEN committed_model ELSE model END AS model,"
    " CASE WHEN written_by_request IS NOT NULL THEN committed_effort ELSE effort END AS effort,"
    " CASE WHEN written_by_request IS NOT NULL THEN committed_task ELSE task END AS task,"
    " CASE WHEN written_by_request IS NOT NULL THEN committed_task_id ELSE task_id END AS task_id,"
    " CASE WHEN written_by_request IS NOT NULL THEN committed_connection_id"
    "  ELSE connection_id END AS connection_id,"
    " extract(epoch FROM now() - used_at)::float8 AS idle_seconds"
    " FROM core.sessions WHERE workspace_id = $1 AND cardinality($3::bytea[]) > 0"
    " AND key = ANY($3::bytea[])"
    " AND (written_by_request IS NULL OR committed_model IS NOT NULL)"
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
    pinned_model: str | None = None
    """When set, every request uses this one model and never fails over to another."""
    connection_mode: ConnectionMode = "any"
    """any, prefer (ordered targets first) or only (hard allowlist)."""
    connection_targets: tuple[ConnectionTarget, ...] = ()
    """Ordered provider/provider_group targets, never connection ids or model makers."""
    task_reader: str | None = field(default=None, compare=False)
    """The decision model: None for the server's own, "off", or one it allows. Saved apart."""
    judge_model: str | None = field(default=None, compare=False)
    judge_host: str | None = field(default=None, compare=False)
    """The judge the workspace agreed to. None: it did not. Saved apart."""

    def __post_init__(self) -> None:
        if any(not isinstance(item, ConnectionTarget) for item in self.connection_targets):
            object.__setattr__(
                self, "connection_targets", read_targets(list(self.connection_targets))
            )

    @property
    def model_mode(self) -> ModelMode:
        """Derived policy: pin wins, then a non-empty list, else automatic."""
        if self.pinned_model is not None:
            return "pinned"
        return "only" if self.models else "auto"

    @property
    def limited(self) -> bool:
        return bool(self.models or self.blocked or self.pinned_model)

    @property
    def rules(self) -> Rules:
        if self.pinned_model is not None:
            return Rules(frozenset({self.pinned_model}), self.blocked, no_training=self.no_training)
        return Rules(self.models, self.blocked, no_training=self.no_training)

    @property
    def connection_policy(self) -> ConnectionPolicy:
        return ConnectionPolicy(self.connection_mode, self.connection_targets)


def narrowed(chosen: Preferences, key: Key) -> Preferences:
    """What the workspace allows, kept to the models this key may use."""
    allowed_by_key = frozenset(canonical_model_id(model) for model in key.models)
    if not allowed_by_key:
        return chosen
    if chosen.pinned_model is not None:
        if chosen.pinned_model not in allowed_by_key:
            message = "This key's models are not on the workspace's list, so it can use none."
            raise ApiError(403, "KEY_HAS_NO_MODEL", message)
        return chosen
    both = allowed_by_key & chosen.models if chosen.models else allowed_by_key
    blocked = Rules(blocked=chosen.blocked)
    # An empty list would mean any model.
    if all(customer_refuses(model, blocked) is not None for model in both):
        message = "This key's models are blocked or unlisted in the workspace, so it can use none."
        raise ApiError(403, "KEY_HAS_NO_MODEL", message)
    return replace(chosen, models=both)


def connection_policy_for(chosen: Preferences, key: Key) -> ConnectionPolicy:
    """The workspace policy intersected with a key's hard connection allowlist."""
    workspace = chosen.connection_policy
    try:
        key_targets = read_targets(key.connection_targets)
    except ConnectionTargetError as exc:
        raise ApiError(
            403, "KEY_HAS_NO_CONNECTION", "This key's saved connection targets are not valid."
        ) from exc
    if not key_targets:
        return workspace
    key_allowed = frozenset(provider for target in key_targets for provider in _providers(target))
    workspace_allowed = workspace.allowed_providers
    if not key_allowed or (workspace_allowed is not None and not (workspace_allowed & key_allowed)):
        raise ApiError(
            403,
            "KEY_HAS_NO_CONNECTION",
            "This key's connections are not allowed by this workspace's connection policy.",
        )
    return ConnectionPolicy(chosen.connection_mode, chosen.connection_targets, key_targets)


def _providers(target: ConnectionTarget) -> tuple[str, ...]:
    from .connection_policy import target_providers

    return target_providers(target)


def _read(row: asyncpg.Record) -> Preferences:
    try:
        targets = read_targets(row["connection_targets"])
    except ConnectionTargetError as exc:
        raise ApiError(
            500, "POLICY_INVALID", "This workspace's saved connection policy is not valid."
        ) from exc
    return Preferences(
        setting=row["setting"],
        models=frozenset(row["models"]),
        blocked=frozenset(row["blocked"]),
        no_training=row["no_training"],
        version=row["updated_at"].isoformat(),
        pinned_model=row["pinned_model"],
        connection_mode=row["connection_mode"],
        connection_targets=targets,
        task_reader=row["task_reader"],
        judge_model=row["judge_model"],
        judge_host=row["judge_host"],
    )


class PreferenceStore:
    def __init__(self, pool: Database, own_key_spend: bool = False) -> None:
        self._own_key_spend = own_key_spend
        self._pool = pool

    async def get(
        self, workspace: str, conn: asyncpg.pool.PoolConnectionProxy | None = None
    ) -> Preferences:
        """The defaults if nothing was saved. Database errors are raised, never hidden.

        Give `conn` inside a transaction, which must not wait for a second connection.
        """
        row = await (conn or self._pool).fetchrow(
            "SELECT setting, models, blocked, no_training, pinned_model, connection_mode,"
            " connection_targets, task_reader, judge_model, judge_host, updated_at"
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
        row = await self._pool.fetchrow(
            _WITH_BALANCE, key.workspace, key.id, list(sessions), self._own_key_spend
        )
        if row is None:
            raise missing("workspace")
        chosen = Preferences() if row["setting"] is None else _read(row)
        balance = Balance(row["cap_nanos"], row["held_nanos"], row["spent_nanos"])
        if row["connected"]:
            # A workspace with connections is served only by them.
            limit = row["own_cap_nanos"]
            balance = Balance(
                limit or 0,
                row["own_held_nanos"],
                row["own_counted_nanos"],
                own_key=True,
                unlimited=limit is None,
            )
        if row["limit_nanos"] is not None:
            own = Balance(row["limit_nanos"], row["key_held"], row["key_spent"], True)
            balance = min(balance, own, key=lambda b: float("inf") if b.unlimited else b.left_nanos)
        saved: tuple[Pin, bytes] | None = None
        if row["session_key"] is not None and row["session_model"] is not None:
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
            "SELECT key, connection_id, committed_connection_id, written_by_request, revision"
            " FROM core.session_connections"
            " WHERE workspace_id = $1 AND key = ANY($2::bytea[])"
            " ORDER BY array_position($2::bytea[], key) LIMIT 1",
            workspace,
            keys,
        )
        if row is None:
            return ConnectionMemory(key=keys[0], snapshotted=True, workspace=workspace)
        if row["committed_connection_id"] is not None:
            before = row["committed_connection_id"]
        elif row["written_by_request"] is None:
            before = row["connection_id"]
        else:
            before = None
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
        targets = json.dumps([target.as_dict() for target in chosen.connection_targets])
        try:
            saved = await (conn or self._pool).fetchval(
                "INSERT INTO core.preferences"
                " (workspace_id, setting, models, blocked, no_training, pinned_model,"
                "  connection_mode, connection_targets, updated_by)"
                " VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9)"
                " ON CONFLICT (workspace_id) DO UPDATE"
                " SET setting = excluded.setting, models = excluded.models,"
                " blocked = excluded.blocked, no_training = excluded.no_training,"
                " pinned_model = excluded.pinned_model,"
                " connection_mode = excluded.connection_mode,"
                " connection_targets = excluded.connection_targets,"
                " updated_by = excluded.updated_by, updated_at = now() RETURNING updated_at",
                workspace,
                chosen.setting,
                sorted(chosen.models),
                sorted(chosen.blocked),
                chosen.no_training,
                chosen.pinned_model,
                chosen.connection_mode,
                targets,
                by,
            )
        except asyncpg.ForeignKeyViolationError as exc:
            raise missing("workspace") from exc
        return str(saved.isoformat())

    async def save_reader(
        self,
        workspace: str,
        choice: str | None,
        by: uuid.UUID | None,
        conn: asyncpg.pool.PoolConnectionProxy,
    ) -> None:
        """Change only the decision model, so the version of the other choices stays."""
        await conn.execute(
            "INSERT INTO core.preferences (workspace_id, task_reader, updated_by, updated_at)"
            " VALUES ($1, $2, $3, $4)"
            " ON CONFLICT (workspace_id) DO UPDATE SET task_reader = excluded.task_reader",
            workspace,
            choice,
            by,
            _NEVER_SAVED,
        )

    async def save_judge(
        self,
        workspace: str,
        agreed: tuple[str, str] | None,
        by: uuid.UUID,
        conn: asyncpg.pool.PoolConnectionProxy,
    ) -> None:
        """Turn the judge on for a model and host, or off. Records who and when."""
        model, host = agreed or (None, None)
        await conn.execute(
            "INSERT INTO core.preferences (workspace_id, judge_model, judge_host, judge_by,"
            " judge_at, updated_by, updated_at) VALUES ($1, $2, $3, $4, now(), $4, $5)"
            " ON CONFLICT (workspace_id) DO UPDATE SET judge_model = excluded.judge_model,"
            " judge_host = excluded.judge_host, judge_by = excluded.judge_by,"
            " judge_at = excluded.judge_at",
            workspace,
            model,
            host,
            by,
            _NEVER_SAVED,
        )

    async def anyone_limits(self) -> bool:
        """Whether any workspace has a list, a block or a pin that has to be kept."""
        found = await self._pool.fetchval(
            "SELECT 1 FROM core.preferences"
            " WHERE cardinality(models) + cardinality(blocked) > 0"
            " OR pinned_model IS NOT NULL LIMIT 1"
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
    own: frozenset[str] = frozenset(),
) -> Warnings:
    """Refuse a choice that cannot work. Returns warnings about one that can.

    `others` are further names that can be blocked. What was `saved` before may stay, even if it
    has left the catalog since. So may a saved connection target whose provider or group is no
    longer known: it is kept as saved and allows no provider, so an "only" list never widens.
    `own` are the names in `cards` that only this workspace's own model lists offer: `auto`
    never picks them, so they are no backup.
    """
    before = saved or Preferences()
    for name, entries in (
        ("models", chosen.models),
        ("blocked", chosen.blocked),
        ("connection_targets", chosen.connection_targets),
    ):
        if len(entries) > MOST_ENTRIES:
            raise invalid(f"{name} can have at most {MOST_ENTRIES} entries.")
    new = [t for t in chosen.connection_targets if t not in before.connection_targets]
    try:
        parse_targets(new)  # refuses unknown names
        validate_workspace_policy(chosen.connection_mode, chosen.connection_targets, known=False)
    except ConnectionTargetError as exc:
        raise invalid(str(exc)) from exc
    models = _names(cards)
    _refuse_unknown(chosen.models - models - before.models)
    if chosen.pinned_model is not None:
        pin = chosen.pinned_model
        if pin not in models and pin != before.pinned_model:
            raise invalid(f"The pinned model is not in the catalog: {pin[:100]}.")
        if chosen.models and chosen.models != frozenset({pin}):
            raise invalid("A pinned model cannot be combined with other models.")
        if customer_refuses(pin, Rules(blocked=chosen.blocked)) is not None:
            raise invalid("A pinned model cannot also be blocked.")
        if pin in models and not usable(chosen, cards):
            raise invalid("The pinned model cannot be used.")
    _refuse_unknown(chosen.blocked - models - others - before.blocked)
    left = _left(chosen, cards, own)
    different = _different(left)
    if chosen.limited and chosen.pinned_model is None and different < FEWEST_MODELS:
        only_own = (
            " Models only on your connections are never picked automatically, so they do not count."
            if chosen.models & own
            else ""
        )
        raise invalid(
            f"Your choices leave {different} usable model{'' if different == 1 else 's'}."
            f" Leave at least {FEWEST_MODELS}, so there is a backup.{only_own}"
        )
    return _warnings(chosen, cards, left)


def _left(chosen: Preferences, cards: Sequence[Card], own: frozenset[str]) -> list[Card]:
    """What the choice leaves to be used: without a pin, `auto` picks, and never from `own`."""
    if chosen.pinned_model is None:
        cards = [card for card in cards if card["model_id"] not in own]
    return usable(chosen, cards)


def backup_warning(
    chosen: Preferences, cards: Sequence[Card], reachable: set[str], own: frozenset[str]
) -> dict[str, str] | None:
    """A warning when the choice leaves no model, or no backup, that can be served now.

    `reachable` is what can actually serve the workspace. Nothing is refused because of it.
    """
    if not chosen.limited:
        return None
    left = _left(chosen, cards, own)
    serving = [c for c in left if c["model_id"] in reachable]
    pin = chosen.pinned_model
    if pin is not None:
        if serving:
            return None
        message = (
            f"The pinned model {pin} cannot be served here now, so requests that leave the model"
            " to Heimdall will fail. Connect a provider that offers it, or pin another."
        )
    else:
        count = _different(serving)
        # With too few left at all, the other warning already says so.
        if count >= FEWEST_MODELS or (count == _different(left) and count > 0):
            return None
        if count:
            message = (
                f"Only 1 of the models your choices allow can be served here now"
                f" ({serving[0]['model_id']}), so there is no backup."
                " Connect a provider that offers another, or allow one that can be served."
            )
        else:
            message = (
                "None of the models your choices allow can be served here now, so requests that"
                " leave the model to Heimdall will fail. Connect a provider that offers them,"
                " or choose other models."
            )
    return {"code": "NO_BACKUP_NOW", "message": message}


async def _shown(
    request: Request,
    workspace: str,
    chosen: Preferences,
    cards: Sequence[Card],
    others: frozenset[str],
    own: frozenset[str],
) -> dict[str, Any]:
    """`_show`, plus what only the connections can tell. Never call it inside a transaction."""
    found = _show(chosen, cards, others, own)
    answers = getattr(request.app.state, "answers", None)
    if answers is None or not chosen.limited:
        return found
    try:
        reachable = await answers.reachable(workspace, chosen)
        if reachable is not None:
            warning = backup_warning(chosen, cards, reachable, own)
            if warning is not None:
                found["warnings"] = [*found["warnings"], warning]
    except Exception:  # The choice is saved: a warning must not turn that into a failure.
        log.exception("workspace %s: could not check which models can be served", workspace)
    return found


def _different(cards: Iterable[Card]) -> int:
    """One model sold in two ways, such as `x` and `x:free`, is no backup for itself."""
    return len({c["model_id"].split(":")[0] for c in cards})


def no_longer_available(
    chosen: Preferences, cards: Iterable[Card], others: frozenset[str] = frozenset()
) -> list[str]:
    """Saved models that have since left the catalog."""
    models = _names(cards)
    found = (chosen.models - models) | (chosen.blocked - models - others)
    if chosen.pinned_model is not None and chosen.pinned_model not in models:
        found |= {chosen.pinned_model}
    return sorted(found)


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
    names = {chosen.pinned_model} if chosen.pinned_model else chosen.models
    return any(
        name is not None and customer_refuses(name, only_blocked) is not None for name in names
    )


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
    if chosen.pinned_model is not None:
        warn(
            not left,
            "TOO_FEW_MODELS",
            f"The pinned model {chosen.pinned_model} is no longer available.",
        )
        return found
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


# --- Routes and options ---------------------------------------------------------------------


class Choice(BaseModel):
    """Everything a workspace chooses.

    Omitted fields keep their saved values, including `setting`, `models`, `blocked`,
    `no_training`, the pin and the connection policy. An explicit field replaces the saved one.
    """

    model_config = ConfigDict(extra="forbid")

    setting: Setting = DEFAULT
    models: Annotated[list[str], Field(max_length=MOST_ENTRIES)] = []
    blocked: Annotated[list[str], Field(max_length=MOST_ENTRIES)] = []
    no_training: bool = False
    version: str | None = None
    """The version this change started from, as shown. If given, a newer one is not overwritten."""
    pinned_model: str | None = None
    connection_mode: ConnectionMode = "any"
    connection_targets: Annotated[list[dict[str, Any]], Field(max_length=MOST_ENTRIES)] = []
    makers: Annotated[list[str], Field(max_length=MOST_ENTRIES)] = []
    """Maker parent names, expanded to current leaves before saving."""
    families: Annotated[list[str], Field(max_length=MOST_ENTRIES)] = []
    """Family parent names, expanded to current leaves before saving."""

    def refuse_if_stale(self, saved: Preferences) -> None:
        never = self.version is None and saved.version == _NEVER_SAVED.isoformat()
        if "version" in self.model_fields_set and self.version != saved.version and not never:
            message = "Someone else has changed these settings since. Read them again first."
            raise ApiError(409, "CHANGED_MEANWHILE", message)

    def resolve(self, saved: Preferences, cards: Sequence[Card]) -> Preferences:
        """Combine this request with what was saved, preserving omitted fields."""
        given = self.model_fields_set
        has_selection = bool({"models", "makers", "families"} & set(given))
        if has_selection:
            try:
                expanded = expand_selection(
                    cards,
                    self.models,
                    makers=self.makers,
                    families=self.families,
                    limit=MOST_ENTRIES,
                )
            except ModelTreeError as exc:
                raise invalid(str(exc)) from exc
            models = expanded.leaves
        else:
            models = saved.models
        if "blocked" in given:
            blocked = frozenset(canonical_model_id(name) for name in self.blocked)
        else:
            blocked = saved.blocked
        if "no_training" in given:
            no_training = self.no_training
        else:
            no_training = saved.no_training
        if "setting" in given:
            setting = self.setting
        else:
            setting = saved.setting
        if "pinned_model" in given:
            pinned = None if self.pinned_model is None else canonical_model_id(self.pinned_model)
        else:
            pinned = saved.pinned_model
        if "connection_mode" in given:
            mode = self.connection_mode
        else:
            mode = saved.connection_mode
        if "connection_targets" in given:
            try:
                targets = parse_targets(self.connection_targets, known=False)  # see `check`
            except ConnectionTargetError as exc:
                raise invalid(str(exc)) from exc
        elif "connection_mode" in given and self.connection_mode == "any":
            targets = ()
        else:
            targets = saved.connection_targets
        return Preferences(
            setting=setting,
            models=models,
            blocked=blocked,
            no_training=no_training,
            pinned_model=pinned,
            connection_mode=mode,
            connection_targets=targets,
        )

    @property
    def preferences(self) -> Preferences:
        """This body on its own, without stored values. Kept for callers and tests."""
        return Preferences(
            self.setting,
            frozenset(canonical_model_id(name) for name in self.models),
            frozenset(canonical_model_id(name) for name in self.blocked),
            self.no_training,
            pinned_model=(
                None if self.pinned_model is None else canonical_model_id(self.pinned_model)
            ),
            connection_mode=self.connection_mode,
            connection_targets=parse_targets(self.connection_targets),
        )


class ReaderChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choice: Annotated[str, Field(min_length=1, max_length=300)]
    """"default", "off" or a model from the list shown."""


def _show_reader(saved: str | None, readers: "Readers") -> dict[str, Any]:
    default = readers.default
    return {
        "choice": "default" if saved is None else saved,
        "default_model": None if default is None else default.model,
        "models": [
            {"model": name, "input_usd_per_million": str(reader.input_usd_per_million)}
            for name, reader in readers.offered.items()
        ],
        # False when the saved model has been taken off the server's list, so nothing is read.
        "available": saved is None or saved == OFF or readers.chosen(saved) is not None,
    }


def _readers(request: Request) -> "Readers":
    from .reader import Readers

    answers = getattr(request.app.state, "answers", None)
    return Readers() if answers is None else answers.readers


def _choice(body: ReaderChoice, readers: "Readers") -> str | None:
    """What to save, if this server allows it."""
    choice = None if body.choice == "default" else body.choice
    if choice is not None and choice != OFF and readers.chosen(choice) is None:
        raise invalid("This server does not allow that decision model.")
    return choice


def _show(
    chosen: Preferences,
    cards: Sequence[Card],
    others: frozenset[str],
    own: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    left = _left(chosen, cards, own)
    return {
        "setting": chosen.setting,
        "models": sorted(chosen.models),
        "blocked": sorted(chosen.blocked),
        "no_training": chosen.no_training,
        "version": chosen.version,
        "models_left": _different(left),
        "warnings": _warnings(chosen, cards, left),
        "no_longer_available": no_longer_available(chosen, cards, others),
        "model_mode": chosen.model_mode,
        "pinned_model": chosen.pinned_model,
        "connection_mode": chosen.connection_mode,
        "connection_targets": [target.as_dict() for target in chosen.connection_targets],
    }


def model_allowed(chosen: Preferences, model_id: str) -> bool:
    """Whether this workspace's effective model policy and blocks allow this model leaf."""
    return customer_refuses(model_id, chosen.rules) is None


def allowed_cards(chosen: Preferences, cards: Sequence[Card]) -> list[Card]:
    """Catalog leaves allowed by this workspace's effective model policy and blocks."""
    return [card for card in cards if model_allowed(chosen, card["model_id"])]


def policy_options(
    chosen: Preferences,
    cards: Sequence[Card],
    others: frozenset[str] = frozenset(),
    *,
    allowed_connection_providers: frozenset[str] | None = None,
    own: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """The effective tree, leaves, connection target choices and policy for endpoints."""
    allowed = allowed_cards(chosen, cards)
    tree = build_tree(allowed)
    left = _left(chosen, cards, own)
    selected = set(chosen.models)
    if chosen.pinned_model is not None:
        selected.add(chosen.pinned_model)
    warnings = [
        *_warnings(chosen, cards, left),
        *parent_warnings(cards, selected, pinned=chosen.pinned_model),
    ]
    policy_allowed = chosen.connection_policy.allowed_providers
    effective_allowed = (
        policy_allowed if allowed_connection_providers is None else allowed_connection_providers
    )
    return {
        "setting": chosen.setting,
        "model_mode": chosen.model_mode,
        "pinned_model": chosen.pinned_model,
        "models": sorted(chosen.models),
        "blocked": sorted(chosen.blocked),
        "no_training": chosen.no_training,
        "version": chosen.version,
        "models_left": _different(left),
        "leaf_ids": tree["leaf_ids"],
        "allowed_models": tree["leaf_ids"],
        "tree": tree,
        "no_longer_available": no_longer_available(chosen, cards, others),
        "warnings": warnings,
        "connection_mode": chosen.connection_mode,
        "connection_targets": [target.as_dict() for target in chosen.connection_targets],
        "allowed_connection_providers": (
            None if effective_allowed is None else sorted(effective_allowed)
        ),
        "provider_groups": public_groups_for(allowed_connection_providers),
        "providers": public_providers_for(allowed_connection_providers),
        "available_connection_targets": connection_target_choices(allowed_connection_providers),
    }


async def _with_own(
    request: Request, workspace: str, shared: Sequence[Card]
) -> tuple[Sequence[Card], frozenset[str]]:
    """The cards this workspace can choose from, and which of them are its own alone."""
    mine = await own_cards(request, workspace, shared)
    return (*shared, *mine), frozenset(card["model_id"] for card in mine)


def preference_routes(
    me: Callable[..., Any],
    access: Callable[[], Access],
    wishes: "Wishes",
) -> APIRouter:
    """`me` is the dependency function that finds the signed-in person."""
    from .people import _private, database  # here, so that people.py may import this file

    store = wishes.store

    routes = APIRouter(
        prefix="/v1/workspaces/{workspace}/routing", dependencies=[Depends(_private)]
    )
    Me = Annotated[Person, Depends(me)]

    @routes.get("")
    async def show(workspace: str, me: Me, request: Request) -> dict[str, Any]:
        others = wishes.others  # as they are now
        async with database():
            await access().workspace(me, workspace)
            cards, own = await _with_own(request, workspace, wishes.cards)
            chosen = await store().get(workspace)
        return await _shown(request, workspace, chosen, cards, others, own)

    @routes.get("/options")
    async def options(workspace: str, me: Me, request: Request) -> dict[str, Any]:
        others = wishes.others  # as they are now
        async with database():
            await access().workspace(me, workspace)
            cards, own = await _with_own(request, workspace, wishes.cards)
            chosen = await store().get(workspace)
        return {"workspace": workspace, **policy_options(chosen, cards, others, own=own)}

    @routes.get("/reader")
    async def show_reader(workspace: str, me: Me, request: Request) -> dict[str, Any]:
        async with database():
            await access().workspace(me, workspace)
            chosen = await store().get(workspace)
        return _show_reader(chosen.task_reader, _readers(request))

    @routes.put("/reader")
    async def save_reader(
        workspace: str, body: ReaderChoice, me: Me, request: Request
    ) -> dict[str, Any]:
        readers = _readers(request)
        async with database(), access().as_member(me, workspace, MANAGES_PEOPLE) as (conn, _):
            choice = _choice(body, readers)
            await store().save_reader(workspace, choice, me.account_id, conn)
        log.info(
            "workspace %s: decision model set to %r by %s", workspace, body.choice, me.account_id
        )
        return _show_reader(choice, readers)

    @routes.put("")
    async def save(workspace: str, body: Choice, me: Me, request: Request) -> dict[str, Any]:
        others = wishes.others  # as they are now
        async with database():
            # Membership first, and before the change takes a connection for itself.
            await access().workspace(me, workspace)
            cards, own = await _with_own(request, workspace, wishes.cards)
        async with database(), access().as_member(me, workspace, MANAGES_PEOPLE) as (conn, _):
            saved = await store().get(workspace, conn)
            body.refuse_if_stale(saved)
            chosen = body.resolve(saved, cards)
            check(chosen, cards, others, saved, own)
            version = await store().save(workspace, chosen, me.account_id, conn)
            chosen = replace(chosen, version=version)
        return await _shown(request, workspace, chosen, cards, others, own)

    return routes


def operator_preference_routes(
    operator: Callable[..., Any],
    wishes: "Wishes",
) -> APIRouter:
    """The same for the operator. `operator` is the dependency that refuses anyone else."""
    from .people import _private, database

    store = wishes.store
    routes = APIRouter(
        prefix="/v1/operator/workspaces/{workspace}/routing",
        dependencies=[Depends(operator), Depends(_private)],
    )

    async def must_exist(workspace: str) -> None:
        if not await store().workspace_exists(workspace):
            raise missing("workspace")

    @routes.get("")
    async def show(workspace: str, request: Request) -> dict[str, Any]:
        others = wishes.others  # as they are now
        async with database():
            await must_exist(workspace)
            cards, own = await _with_own(request, workspace, wishes.cards)
            chosen = await store().get(workspace)
        return await _shown(request, workspace, chosen, cards, others, own)

    @routes.get("/reader")
    async def show_reader(workspace: str, request: Request) -> dict[str, Any]:
        async with database():
            await must_exist(workspace)
            chosen = await store().get(workspace)
        return _show_reader(chosen.task_reader, _readers(request))

    @routes.put("/reader")
    async def save_reader(workspace: str, body: ReaderChoice, request: Request) -> dict[str, Any]:
        readers = _readers(request)
        async with database(), store().changing(workspace) as conn:
            choice = _choice(body, readers)
            await store().save_reader(workspace, choice, None, conn)
        log.info("workspace %s: decision model set to %r by the operator", workspace, body.choice)
        return _show_reader(choice, readers)

    @routes.put("")
    async def save(workspace: str, body: Choice, request: Request) -> dict[str, Any]:
        others = wishes.others  # as they are now
        async with database():
            await must_exist(workspace)
            cards, own = await _with_own(request, workspace, wishes.cards)
        async with database(), store().changing(workspace) as conn:
            saved = await store().get(workspace, conn)
            body.refuse_if_stale(saved)
            chosen = body.resolve(saved, cards)
            check(chosen, cards, others, saved, own)
            version = await store().save(workspace, chosen, None, conn)
            chosen = replace(chosen, version=version)
        return await _shown(request, workspace, chosen, cards, others, own)

    return routes
