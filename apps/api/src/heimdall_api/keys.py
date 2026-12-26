"""API keys: making, limiting, pausing, replacing and revoking them.

Everyone who manages keys can manage their own. Only owners and admins can manage other people's.
The limits themselves are kept by the ledger, in the same step that holds the money.
"""

import json
import uuid
from collections.abc import Callable, Mapping, Sequence, Set
from datetime import datetime
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .access import MANAGES_KEYS, MANAGES_PEOPLE, Access, Person, digest, missing
from .connection_policy import (
    ConnectionTargetError,
    parse_targets,
    read_targets,
    target_providers,
)
from .connections import PROVIDERS
from .db import Database
from .errors import ApiError, invalid
from .model_identity import canonical_model_id
from .money import MAX_CAP_NANOS, nanos_to_usd, usd_to_nanos
from .preferences import Preferences, PreferenceStore, model_allowed, policy_options
from .secret import make_secret
from .workspace_models import own_cards

USUAL_DAYS = 90
MOST_GRACE_HOURS = 168
MOST_MODELS = 200
EVENTS_SHOWN = 100

KeyAccess = Literal["call", "read", "full"]
Period = Literal["day", "week", "month"]


# --- What can be asked for ----------------------------------------------------------------------


class _Limits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    models: Annotated[list[str], Field(max_length=MOST_MODELS)] = []
    connection_targets: Annotated[list[dict[str, Any]], Field(max_length=MOST_MODELS)] = []
    connection_mode: str | None = None
    """Keys can only narrow; 'prefer' is refused. Non-empty targets are an only-mode allowlist."""
    limit_usd: str | None = None
    """The most it may spend. None for no limit of its own."""
    limit_period: Period | None = None
    """How often the limit starts again. None for never."""
    requests_per_minute: Annotated[int, Field(ge=1, le=100_000)] | None = None
    expires_in_days: Annotated[int, Field(ge=1, le=365)] | None = USUAL_DAYS
    """None for a key that never expires, which has to be asked for."""


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class NewKey(_Limits):
    name: Name
    access: KeyAccess = "call"
    """Fixed once made, so a key already handed out can never quietly gain powers."""


class KeyChange(_Limits):
    """Only what is given changes."""

    name: Name = ""
    paused: bool = False


class Replacement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grace_hours: Annotated[int, Field(ge=0, le=MOST_GRACE_HOURS)] = 24
    """How long the old one keeps working. Use 0 if it may have leaked."""
    expires_in_days: Annotated[int, Field(ge=1, le=365)] | None = USUAL_DAYS


def _columns(
    asked: _Limits,
    known: Set[str] | None,
    *,
    stored_has_targets: bool = False,
) -> dict[str, Any]:
    """The given settings, as they are stored. The expiry is worked out by the database."""
    given = asked.model_dump(
        exclude={
            "expires_in_days",
            "limit_usd",
            "connection_targets",
            "connection_mode",
        },
        exclude_unset=True,
    )
    if "models" in asked.model_fields_set:
        if asked.models and known is None:
            raise invalid("This server cannot keep a key to a list of models.")
        resolved = sorted({canonical_model_id(model) for model in asked.models})
        if known is not None and (unknown := sorted(set(resolved) - known)):
            raise invalid(f"These models are not in the catalog: {', '.join(unknown[:3])[:300]}.")
        given["models"] = resolved
    if "connection_targets" in asked.model_fields_set:
        try:
            parsed = parse_targets(asked.connection_targets)
        except ConnectionTargetError as exc:
            raise invalid(str(exc)) from exc
        given["connection_targets"] = [target.as_dict() for target in parsed]
    if "connection_mode" in asked.model_fields_set:
        if asked.connection_mode == "prefer":
            raise invalid(
                "A key cannot prefer or order connections; connection_targets can only narrow them."
            )
        if asked.connection_mode not in (None, "any", "only"):
            raise invalid("A key connection_mode can only be 'only' or 'any'.")
        if asked.connection_mode == "any":
            if asked.connection_targets:
                raise invalid("A key cannot use connection_mode 'any' with connection_targets.")
            given["connection_targets"] = []
        elif asked.connection_mode == "only":
            supplied = "connection_targets" in asked.model_fields_set
            has_targets = bool(asked.connection_targets) if supplied else stored_has_targets
            if not has_targets:
                raise invalid("A key needs connection_targets when connection_mode is 'only'.")
    if "limit_usd" in asked.model_fields_set:
        given["limit_nanos"] = None if asked.limit_usd is None else _amount(asked.limit_usd)
    return given


def allowed_workspace_models(chosen: Preferences, known: Set[str] | None = None) -> frozenset[str]:
    """The model leaves a key may be narrowed to by this workspace's effective policy."""
    if known is None:
        candidates = set(chosen.models)
        if chosen.pinned_model is not None:
            candidates.add(chosen.pinned_model)
    else:
        candidates = set(known)
    return frozenset(model for model in candidates if model_allowed(chosen, model))


def allowed_workspace_providers(chosen: Preferences) -> frozenset[str]:
    """Provider ids allowed by the workspace connection policy (all when any/prefer)."""
    allowed = chosen.connection_policy.allowed_providers
    if allowed is None:
        return frozenset(provider.id for provider in PROVIDERS)
    return allowed


def _amount(given: str) -> int:
    try:
        nanos = usd_to_nanos(given)
    except ValueError as exc:
        raise invalid("limit_usd must be an amount such as '25.00'.") from exc
    if nanos > MAX_CAP_NANOS:
        raise invalid("limit_usd must be between 0 and 1000000.")
    return nanos


# --- Storing them -------------------------------------------------------------------------------

_SHOWN = (
    "SELECT k.*, a.email AS created_by_email, coalesce(k.expires_at <= now(), false) AS expired,"
    " k.old_until > now() AS old_works,"
    " CASE WHEN k.period_start < core.period_start(k.limit_period)"
    " THEN 0 ELSE greatest(0, k.spent_nanos - core.covered_of_key(k.id)) END AS spent_now"
    " FROM core.api_keys k LEFT JOIN core.accounts a ON a.id = k.created_by"
)


def _iso(when: datetime | None) -> str | None:
    return None if when is None else when.isoformat()


def show_key(row: asyncpg.Record) -> dict[str, Any]:
    limit = row["limit_nanos"]
    try:
        targets = read_targets(row["connection_targets"])
    except ConnectionTargetError as exc:
        raise ApiError(
            500, "KEY_TARGETS_INVALID", "This key's saved connection targets are not valid."
        ) from exc
    status = (
        "revoked"
        if row["revoked_at"]
        else "expired"
        if row["expired"]
        else "paused"
        if row["paused_at"]
        else "active"
    )
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "ending": row["ending"],
        "status": status,
        "environment": row["environment"],
        "created_by": row["created_by_email"],
        "created_at": _iso(row["created_at"]),
        "expires_at": _iso(row["expires_at"]),
        "last_used_at": _iso(row["last_used_at"]),
        "revoked_at": _iso(row["revoked_at"]),
        "old_key_works_until": _iso(row["old_until"]) if row["old_works"] else None,
        "access": row["access"],
        "models": sorted(row["models"]),
        "connection_targets": [target.as_dict() for target in targets],
        "connection_mode": "only" if targets else "inherit",
        "limit": None if limit is None else nanos_to_usd(limit),
        "limit_period": row["limit_period"],
        # Since the limit last started again.
        "spent": nanos_to_usd(row["spent_now"]),
        "held": nanos_to_usd(row["held_nanos"]),
        "requests_per_minute": row["requests_per_minute"],
    }


async def key_usage(pool: Database, key: uuid.UUID) -> dict[str, Any] | None:
    """What a program may know about its own key's limit. None if it has none."""
    row = await pool.fetchrow(f"{_SHOWN} WHERE k.id = $1", key)
    if row is None or row["limit_nanos"] is None:
        return None
    left = row["limit_nanos"] - row["held_nanos"] - row["spent_now"]
    shown = show_key(row)
    names = ("limit", "limit_period", "held", "spent")
    return {**{n: shown[n] for n in names}, "remaining": nanos_to_usd(max(0, left))}


class Keys:
    def __init__(
        self,
        access: Access,
        *,
        preferences: PreferenceStore | None = None,
    ) -> None:
        self._access = access
        self._preferences = preferences

    async def _check_workspace(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        asked: _Limits,
        known: Set[str] | None,
        saved: Set[str] = frozenset(),
    ) -> None:
        """Keep a key's narrowing inside what its workspace currently allows at save time."""
        if self._preferences is None:
            return
        if not {"models", "connection_targets"} & set(asked.model_fields_set):
            return
        chosen = await self._preferences.get(workspace, conn)
        if "models" in asked.model_fields_set and asked.models:
            allowed = allowed_workspace_models(chosen, known) | saved
            outside = sorted({canonical_model_id(model) for model in asked.models} - allowed)
            if outside:
                raise invalid(
                    "These models are outside the workspace's allowed models: "
                    + ", ".join(outside[:3])[:300]
                )
        if "connection_targets" in asked.model_fields_set and asked.connection_targets:
            allowed_providers = allowed_workspace_providers(chosen)
            outside_targets: list[str] = []
            for target in parse_targets(asked.connection_targets):
                if not set(target_providers(target)) <= allowed_providers:
                    outside_targets.append(f"{target.kind}:{target.id}")
            if outside_targets:
                raise invalid(
                    "These connection targets are outside the workspace's connection policy: "
                    + ", ".join(outside_targets[:3])[:300]
                )

    async def every(self, person: Person, workspace: str) -> list[dict[str, Any]]:
        """Owners and admins see all keys. Developers see those they made."""
        async with self._access.as_member(person, workspace, MANAGES_KEYS) as (conn, role):
            rows = await conn.fetch(
                f"{_SHOWN} WHERE k.workspace_id = $1 AND ($2 OR k.created_by = $3)"
                " ORDER BY k.created_at, k.id",
                workspace,
                role in MANAGES_PEOPLE,
                person.account_id,
            )
        return [show_key(r) for r in rows]

    async def create(
        self, person: Person, workspace: str, asked: NewKey, known: Set[str] | None
    ) -> dict[str, Any]:
        """The only reply that ever contains the key."""
        columns, secret = _columns(asked, known), make_secret()
        member = self._access.as_member(person, workspace, MANAGES_KEYS, grants=True)
        async with member as (conn, _):
            await self._check_workspace(conn, workspace, asked, known)
            key = await conn.fetchval(
                "INSERT INTO core.api_keys"
                " (workspace_id, name, digest, ending, created_by, expires_at)"
                " VALUES ($1, $2, $3, $4, $5, now() + make_interval(days => $6)) RETURNING id",
                workspace,
                asked.name,
                digest(secret),
                secret[-4:],
                person.account_id,
                asked.expires_in_days,
            )
            await _set(conn, key, columns)
            shown = show_key(await _one(conn, key))
            await _note(conn, workspace, key, person, "created", _told(columns, asked))
        return {**shown, "key": secret}

    async def change(
        self,
        person: Person,
        workspace: str,
        key: uuid.UUID,
        asked: KeyChange,
        known: Set[str] | None,
    ) -> dict[str, Any]:
        async with self._access.as_member(person, workspace, MANAGES_KEYS) as (conn, role):
            await _mine(conn, person, role, workspace, key)
            stored_has_targets = False
            if (
                "connection_mode" in asked.model_fields_set
                and asked.connection_mode == "only"
                and "connection_targets" not in asked.model_fields_set
            ):
                raw_targets = await conn.fetchval(
                    "SELECT connection_targets FROM core.api_keys WHERE id = $1", key
                )
                try:
                    stored_has_targets = bool(read_targets(raw_targets))
                except ConnectionTargetError as exc:
                    raise ApiError(
                        500,
                        "KEY_TARGETS_INVALID",
                        "This key's saved connection targets are not valid.",
                    ) from exc
            saved: frozenset[str] = frozenset()
            if asked.models:
                # What the key already holds stays savable, even if it has since left the catalog
                # or the workspace's list. Serving still applies both.
                stored = await conn.fetchval("SELECT models FROM core.api_keys WHERE id = $1", key)
                saved = frozenset(canonical_model_id(model) for model in stored)
            if known is not None:
                known = known | saved
            columns = _columns(asked, known, stored_has_targets=stored_has_targets)
            await self._check_workspace(conn, workspace, asked, known, saved)
            await _set(conn, key, columns)
            if "expires_in_days" in asked.model_fields_set:
                await conn.execute(
                    "UPDATE core.api_keys SET expires_at = now() + make_interval(days => $2)"
                    " WHERE id = $1",
                    key,
                    asked.expires_in_days,
                )
            if "limit_period" in columns:
                await _count_again(conn, key)
            await _note(conn, workspace, key, person, "changed", _told(columns, asked))
            return show_key(await _one(conn, key))

    async def replace(
        self, person: Person, workspace: str, key: uuid.UUID, asked: Replacement
    ) -> dict[str, Any]:
        """A new secret for the same key, so its limits, spending and log carry on."""
        secret = make_secret()
        member = self._access.as_member(person, workspace, MANAGES_KEYS, grants=True)
        async with member as (conn, role):
            await _mine(conn, person, role, workspace, key)
            await conn.execute(
                "UPDATE core.api_keys SET digest = $2, ending = $3,"
                " old_digest = CASE WHEN $4 > 0 THEN digest END,"
                # The old one never outlives the day it was made to stop.
                " old_until = least(now() + make_interval(hours => $4), expires_at),"
                " expires_at = now() + make_interval(days => $5) WHERE id = $1",
                key,
                digest(secret),
                secret[-4:],
                asked.grace_hours,
                asked.expires_in_days,
            )
            await _note(conn, workspace, key, person, "replaced", asked.model_dump())
            return {**show_key(await _one(conn, key)), "key": secret}

    async def revoke(self, person: Person, workspace: str, key: uuid.UUID) -> None:
        async with self._access.as_member(person, workspace, MANAGES_KEYS) as (conn, role):
            if await _mine(conn, person, role, workspace, key, revoked_too=True):
                return
            await conn.execute("UPDATE core.api_keys SET revoked_at = now() WHERE id = $1", key)
            await _note(conn, workspace, key, person, "revoked", {})

    async def events(self, person: Person, workspace: str) -> list[dict[str, Any]]:
        async with self._access.as_member(person, workspace, MANAGES_PEOPLE) as (conn, _):
            rows = await conn.fetch(
                "SELECT e.at, e.what, e.detail, a.email, k.name, k.ending FROM core.key_events e"
                " JOIN core.api_keys k ON k.id = e.key_id"
                " LEFT JOIN core.accounts a ON a.id = e.account_id"
                " WHERE e.workspace_id = $1 ORDER BY e.id DESC LIMIT $2",
                workspace,
                EVENTS_SHOWN,
            )
        return [
            {
                "at": r["at"].isoformat(),
                "what": r["what"],
                "by": r["email"],
                "key": r["name"],
                "detail": json.loads(r["detail"]),
            }
            for r in rows
        ]


type _Conn = asyncpg.pool.PoolConnectionProxy


async def _one(conn: _Conn, key: uuid.UUID) -> asyncpg.Record:
    row = await conn.fetchrow(f"{_SHOWN} WHERE k.id = $1", key)
    assert row is not None  # noqa: S101 - keys are never deleted
    return row


async def _mine(
    conn: _Conn,
    person: Person,
    role: str,
    workspace: str,
    key: uuid.UUID,
    *,
    revoked_too: bool = False,
) -> bool:
    """Refuse a key this person may not manage. Returns whether it was revoked already."""
    row = await conn.fetchrow(
        "SELECT environment, created_by, revoked_at FROM core.api_keys"
        " WHERE id = $1 AND workspace_id = $2",
        key,
        workspace,
    )
    if row is None or (role not in MANAGES_PEOPLE and row["created_by"] != person.account_id):
        raise missing("key")
    if row["environment"]:  # The settings are applied again at the next start.
        raise ApiError(409, "SET_BY_ENVIRONMENT", "Change HEIMDALL_API_KEY instead.")
    if row["revoked_at"] is not None and not revoked_too:
        raise ApiError(409, "KEY_REVOKED", "This key was revoked. Make a new one.")
    return row["revoked_at"] is not None


async def _set(conn: _Conn, key: uuid.UUID, columns: Mapping[str, Any]) -> None:
    values = dict(columns)
    paused = values.pop("paused", None)
    if paused is not None:
        await conn.execute(
            "UPDATE core.api_keys SET paused_at = CASE WHEN $2 THEN coalesce(paused_at, now()) END"
            " WHERE id = $1",
            key,
            paused,
        )
    for name, value in values.items():
        # The names come from the fields above, never from a request.
        if name == "connection_targets":
            await conn.execute(
                "UPDATE core.api_keys SET connection_targets = $2::jsonb WHERE id = $1",
                key,
                json.dumps(value),
            )
            continue
        await conn.execute(f"UPDATE core.api_keys SET {name} = $2 WHERE id = $1", key, value)  # noqa: S608


async def _count_again(conn: _Conn, key: uuid.UUID) -> None:
    """What was spent since the new period began. The workspace is locked, so nothing moves."""
    await conn.execute(
        "UPDATE core.api_keys k SET period_start = core.period_start(k.limit_period),"
        " spent_nanos = (SELECT coalesce(sum(coalesce(a.cost_nanos, a.held_nanos)), 0)"
        "  FROM core.attempts a WHERE a.api_key_id = k.id AND a.state IN ('settled', 'unknown')"
        "  AND a.finished_at >= core.period_start(k.limit_period)) WHERE k.id = $1",
        key,
    )


def _told(columns: Mapping[str, Any], asked: _Limits) -> dict[str, Any]:
    """What was set, for the history."""
    told = {k: v for k, v in columns.items() if k != "limit_nanos"}
    if "limit_nanos" in columns:
        told["limit_usd"] = asked.limit_usd
    if isinstance(asked, NewKey) or "expires_in_days" in asked.model_fields_set:
        told["expires_in_days"] = asked.expires_in_days
    return told


async def _note(
    conn: _Conn, workspace: str, key: uuid.UUID, person: Person, what: str, detail: Any
) -> None:
    await conn.execute(
        "INSERT INTO core.key_events (workspace_id, key_id, account_id, what, detail)"
        " VALUES ($1, $2, $3, $4, $5::jsonb)",
        workspace,
        key,
        person.account_id,
        what,
        json.dumps(detail),
    )


# --- Routes -------------------------------------------------------------------------------------


def key_routes(
    me: Callable[..., Any],
    access: Callable[[], Access],
    models: Set[str] | None,
    *,
    preferences: Callable[[], PreferenceStore] | None = None,
    cards: Sequence[Mapping[str, Any]] = (),
) -> APIRouter:
    """`me` is the dependency that finds the signed-in person. `models` are those a key may be
    kept to, or None when this server cannot do that."""
    from .people import _private, database  # here, so that people.py may import this file

    routes = APIRouter(prefix="/v1/workspaces/{workspace}", dependencies=[Depends(_private)])
    Me = Annotated[Person, Depends(me)]

    def keys() -> Keys:
        return Keys(access(), preferences=None if preferences is None else preferences())

    async def nameable(
        request: Request, person: Person, workspace: str, asked: _Limits
    ) -> Set[str] | None:
        """The names a key of this workspace may be kept to."""
        if models is None or "models" not in asked.model_fields_set or not asked.models:
            return models
        await access().workspace(person, workspace)  # Before its models are looked at.
        mine = await own_cards(request, workspace, cards)
        return models | frozenset(card["model_id"] for card in mine)

    @routes.get("/keys")
    async def every(workspace: str, me: Me) -> dict[str, Any]:
        async with database():
            return {"keys": await keys().every(me, workspace)}

    @routes.get("/keys/options")
    async def options(workspace: str, me: Me, request: Request) -> dict[str, Any]:
        async with database():
            async with access().as_member(me, workspace, MANAGES_KEYS) as (conn, _):
                chosen = (
                    await preferences().get(workspace, conn)
                    if preferences is not None
                    else Preferences()
                )
            mine = await own_cards(request, workspace, cards)
        allowed = allowed_workspace_providers(chosen)
        return {
            "workspace": workspace,
            "workspace_version": chosen.version,
            **policy_options(
                chosen,
                (*cards, *mine),
                allowed_connection_providers=allowed,
                own=frozenset(card["model_id"] for card in mine),
            ),
            "allowed_connection_providers": sorted(allowed),
        }

    @routes.post("/keys", status_code=201)
    async def create(workspace: str, body: NewKey, me: Me, request: Request) -> dict[str, Any]:
        async with database():
            known = await nameable(request, me, workspace, body)
            return await keys().create(me, workspace, body, known)

    @routes.get("/key-events")
    async def events(workspace: str, me: Me) -> dict[str, Any]:
        async with database():
            return {"events": await keys().events(me, workspace)}

    @routes.patch("/keys/{key}")
    async def change(
        workspace: str, key: uuid.UUID, body: KeyChange, me: Me, request: Request
    ) -> dict[str, Any]:
        async with database():
            known = await nameable(request, me, workspace, body)
            return await keys().change(me, workspace, key, body, known)

    @routes.post("/keys/{key}/replace")
    async def replace(workspace: str, key: uuid.UUID, body: Replacement, me: Me) -> dict[str, Any]:
        async with database():
            return await Keys(access()).replace(me, workspace, key, body)

    @routes.delete("/keys/{key}", status_code=204)
    async def revoke(workspace: str, key: uuid.UUID, me: Me) -> None:
        async with database():
            await Keys(access()).revoke(me, workspace, key)

    return routes
