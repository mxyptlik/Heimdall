"""Provider accounts a workspace connects. Keys are encrypted at rest and never shown again."""

import base64
import hashlib
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import asyncpg
from cryptography.fernet import Fernet, InvalidToken

from .access import missing
from .db import Database
from .errors import ApiError, invalid

PaidBy = Literal["plan", "use"]
AuthStyle = Literal["bearer", "anthropic", "google"]
FormatName = Literal["chat_completions", "messages", "responses"]

_PROVIDER_WORD = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
# Provider keys are sent in HTTP headers, so only visible ASCII is allowed.
_KEY = re.compile(r"^[\x21-\x7e]{8,1000}$")


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    description: str
    paid_by: PaidBy
    base_url: str
    auth: AuthStyle
    formats: tuple[FormatName, ...]

    def url_for(self, request_format: str) -> str:
        """Where this provider takes one request format."""
        if self.id in _OPENCODE:
            return opencode_base(self.base_url, request_format)
        return self.base_url


_OPENCODE = ("opencode-go", "opencode-zen")


def opencode_base(base_url: str, request_format: str) -> str:
    """OpenCode takes Messages beside its OpenAI address, the other formats at that address."""
    if request_format != "messages":
        return base_url
    return base_url.removesuffix("/openai/v1") + "/anthropic/v1"


def opencode_call(base_url: str, format_name: str, path: str) -> tuple[str, dict[str, str]]:
    """The address of a call to Go or Zen, and the headers its format and rules ask for.

    A client has to name itself: https://opencode.ai/docs/go/
    """
    if format_name not in ("chat", "messages", "responses"):
        raise ValueError(f"unsupported format: {format_name}")
    headers = {"User-Agent": "heimdall"}
    if format_name == "messages":
        headers["anthropic-version"] = "2023-06-01"
    return opencode_base(base_url, format_name) + path, headers


PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="openrouter",
        name="OpenRouter",
        description="One key for many model makers. You pay for what you use.",
        paid_by="use",
        base_url="https://openrouter.ai/api/v1",
        auth="bearer",
        formats=("chat_completions", "messages", "responses"),
    ),
    Provider(
        id="opencode-go",
        name="OpenCode Go",
        description="The models included in your OpenCode Go plan.",
        paid_by="plan",
        base_url="https://opencode.ai/inference/go/openai/v1",
        auth="bearer",
        formats=("chat_completions", "messages", "responses"),
    ),
    Provider(
        id="opencode-zen",
        name="OpenCode Zen",
        description="OpenCode's pay-as-you-go model service.",
        paid_by="use",
        base_url="https://opencode.ai/inference/openai/v1",
        auth="bearer",
        formats=("chat_completions", "messages", "responses"),
    ),
    Provider(
        id="openai",
        name="OpenAI",
        description="The models available to your OpenAI API key.",
        paid_by="use",
        base_url="https://api.openai.com/v1",
        auth="bearer",
        formats=("chat_completions", "responses"),
    ),
    Provider(
        id="anthropic",
        name="Anthropic",
        description="The models available to your Anthropic API key.",
        paid_by="use",
        base_url="https://api.anthropic.com/v1",
        auth="anthropic",
        formats=("messages",),
    ),
    Provider(
        id="google-ai-studio",
        name="Google AI Studio",
        description="The Gemini models available to your Google AI Studio API key.",
        paid_by="use",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        auth="google",
        formats=("chat_completions",),
    ),
    Provider(
        id="vercel",
        name="Vercel AI Gateway",
        description="The models available through your Vercel AI Gateway key.",
        paid_by="use",
        base_url="https://ai-gateway.vercel.sh/v1",
        auth="bearer",
        formats=("chat_completions", "responses"),
    ),
)

BY_ID: dict[str, Provider] = {provider.id: provider for provider in PROVIDERS}


def provider_of(name: str) -> Provider:
    found = BY_ID.get(name)
    if found is None:
        raise invalid("That provider is not supported.")
    return found


def public_providers() -> list[dict[str, Any]]:
    return [
        {
            "id": provider.id,
            "name": provider.name,
            "description": provider.description,
            "paid_by": provider.paid_by,
            "formats": list(provider.formats),
        }
        for provider in PROVIDERS
    ]


@dataclass(frozen=True)
class Connection:
    id: uuid.UUID
    workspace: str
    provider: str
    label: str
    ending: str
    auto_switch: bool
    enabled: bool
    position: int
    created_at: datetime
    models_off: frozenset[str] = frozenset()
    """Canonical model ids this connection must never serve."""
    withdrawn: tuple[tuple[str, datetime], ...] = ()
    """Models its provider refused to this key, and when each is tried again. Only `every` reads
    them."""


def show_connection(connection: Connection) -> dict[str, Any]:
    """What anyone in the workspace may see. Never the key or its ciphertext."""
    provider = BY_ID[connection.provider]
    return {
        "id": str(connection.id),
        "provider": connection.provider,
        "provider_name": provider.name,
        "description": provider.description,
        "paid_by": provider.paid_by,
        "label": connection.label,
        "ending": connection.ending,
        "auto_switch": connection.auto_switch,
        "enabled": connection.enabled,
        "models_off": sorted(connection.models_off),
        "created_at": connection.created_at.isoformat(),
    }


def _cipher(secret: str) -> Fernet:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _row(row: asyncpg.Record) -> Connection:
    return Connection(
        id=row["id"],
        workspace=row["workspace_id"],
        provider=row["provider"],
        label=row["label"],
        ending=row["ending"],
        auto_switch=row["auto_switch"],
        enabled=row["enabled"],
        position=row["position"],
        created_at=row["created_at"],
        models_off=frozenset(row["models_off"]),
        withdrawn=tuple((model, until) for model, until in row.get("withdrawn") or ()),
    )


_COLUMNS = (
    "id, workspace_id, provider, label, ending, auto_switch, enabled, position, created_at,"
    " models_off"
)


class ConnectionStore:
    """Each workspace's connected provider accounts."""

    def __init__(self, pool: Database, secret: str | None) -> None:
        self._pool = pool
        cleaned = None if secret is None else secret.strip()
        self._secret = cleaned or None

    @property
    def available(self) -> bool:
        return self._secret is not None

    def _cipher(self) -> Fernet:
        if self._secret is None:
            raise ApiError(
                503,
                "CONNECTIONS_UNAVAILABLE",
                "Connecting provider accounts is not set up on this server.",
            )
        return _cipher(self._secret)

    @staticmethod
    def _clean_api_key(given: str) -> str:
        key = given.strip()
        if not _KEY.fullmatch(key):
            raise invalid("Enter the provider's API key.")
        return key

    @staticmethod
    def _clean_label(given: str, provider: Provider) -> str:
        label = given.strip()
        if len(label) > 100:
            raise invalid("A connection name can be at most 100 characters.")
        return label or provider.name

    async def every(
        self, workspace: str, conn: asyncpg.pool.PoolConnectionProxy | None = None
    ) -> list[Connection]:
        rows = await (conn or self._pool).fetch(
            f"SELECT {_COLUMNS}, ARRAY(SELECT (r.model, r.until)"  # noqa: S608
            "  FROM core.connection_refusals r WHERE r.connection_id = c.id) AS withdrawn"
            " FROM core.connections c WHERE workspace_id = $1"
            " ORDER BY position, created_at, id",
            workspace,
        )
        return [_row(row) for row in rows]

    async def withdraw(self, connection_id: uuid.UUID, model: str, until: datetime) -> None:
        """Keep a refusal of one model for every server. A removed connection keeps none."""
        await self._pool.execute(
            "INSERT INTO core.connection_refusals AS r (connection_id, model, until)"
            " SELECT id, $2, $3 FROM core.connections WHERE id = $1"
            " ON CONFLICT (connection_id, model)"
            " DO UPDATE SET until = greatest(r.until, EXCLUDED.until)",
            connection_id,
            model,
            until,
        )

    async def enabled(self) -> list[Connection]:
        """Every enabled connection of an active workspace, for background refreshes."""
        rows = await self._pool.fetch(
            f"SELECT {_COLUMNS} FROM core.connections WHERE enabled"  # noqa: S608
            " AND workspace_id IN (SELECT id FROM core.workspaces"
            " WHERE status = 'active' AND deleted_at IS NULL)"
            " ORDER BY workspace_id, position, created_at, id"
        )
        return [_row(row) for row in rows]

    async def create(
        self,
        workspace: str,
        provider_name: str,
        label: str,
        api_key: str,
        created_by: uuid.UUID | None = None,
        *,
        auto_switch: bool = True,
        conn: asyncpg.pool.PoolConnectionProxy | None = None,
    ) -> Connection:
        provider = provider_of(provider_name)
        clean_key = self._clean_api_key(api_key)
        clean_label = self._clean_label(label, provider)
        credential = self._cipher().encrypt(clean_key.encode("utf-8")).decode("ascii")
        try:
            row = await (conn or self._pool).fetchrow(
                "INSERT INTO core.connections"  # noqa: S608 - constant SQL, values are bound
                " (workspace_id, provider, label, credential, ending, auto_switch, created_by,"
                "  position)"
                " VALUES ($1, $2, $3, $4, $5, $6, $7,"
                "  (SELECT coalesce(max(position) + 1, 0) FROM core.connections"
                "   WHERE workspace_id = $1))"
                f" RETURNING {_COLUMNS}",
                workspace,
                provider.id,
                clean_label,
                credential,
                clean_key[-4:],
                auto_switch,
                created_by,
            )
        except asyncpg.UniqueViolationError as exc:
            raise ApiError(
                409,
                "CONNECTION_EXISTS",
                "That provider is already connected. Remove it before adding another key.",
            ) from exc
        except asyncpg.ForeignKeyViolationError as exc:
            raise missing("workspace") from exc
        assert row is not None  # noqa: S101 - INSERT RETURNING always yields one row
        return _row(row)

    async def update(
        self,
        workspace: str,
        connection_id: uuid.UUID,
        *,
        label: str | None = None,
        enabled: bool | None = None,
        auto_switch: bool | None = None,
        conn: asyncpg.pool.PoolConnectionProxy | None = None,
    ) -> Connection:
        if label is not None:
            label = label.strip()
            if not label or len(label) > 100:
                raise invalid("A connection name must be 1 to 100 characters.")
        row = await (conn or self._pool).fetchrow(
            "UPDATE core.connections SET"  # noqa: S608 - constant SQL, values are bound
            " label = COALESCE($3, label),"
            " enabled = COALESCE($4, enabled),"
            " auto_switch = COALESCE($5, auto_switch),"
            " updated_at = now()"
            " WHERE workspace_id = $1 AND id = $2"
            f" RETURNING {_COLUMNS}",
            workspace,
            connection_id,
            label,
            enabled,
            auto_switch,
        )
        if row is None:
            raise missing("connection")
        return _row(row)

    async def set_model_off(
        self,
        workspace: str,
        connection_id: uuid.UUID,
        model: str,
        off: bool,
        *,
        conn: asyncpg.pool.PoolConnectionProxy | None = None,
    ) -> Connection:
        """Turn one model off, or back on, for one connection. Repeating it changes nothing."""
        row = await (conn or self._pool).fetchrow(
            "UPDATE core.connections SET"  # noqa: S608 - constant SQL, values are bound
            " models_off = CASE WHEN $4::boolean"
            "  THEN array_append(array_remove(models_off, $3), $3)"
            "  ELSE array_remove(models_off, $3) END,"
            " updated_at = now()"
            " WHERE workspace_id = $1 AND id = $2"
            f" RETURNING {_COLUMNS}",
            workspace,
            connection_id,
            model,
            off,
        )
        if row is None:
            raise missing("connection")
        return _row(row)

    async def delete(
        self,
        workspace: str,
        connection_id: uuid.UUID,
        *,
        conn: asyncpg.pool.PoolConnectionProxy | None = None,
    ) -> None:
        found = await (conn or self._pool).fetchval(
            "DELETE FROM core.connections WHERE workspace_id = $1 AND id = $2 RETURNING 1",
            workspace,
            connection_id,
        )
        if found is None:
            raise missing("connection")

    async def reorder(
        self,
        workspace: str,
        connection_ids: Sequence[uuid.UUID],
        *,
        seen: Sequence[uuid.UUID] | None = None,
        conn: asyncpg.pool.PoolConnectionProxy | None = None,
    ) -> list[Connection]:
        """Put every workspace connection in this exact order, or change nothing."""
        ordered = list(connection_ids)
        wanted: set[uuid.UUID] = set()
        for connection_id in ordered:
            if connection_id in wanted:
                raise invalid("Each connection can appear only once in the order.")
            wanted.add(connection_id)

        async def apply(runner: asyncpg.pool.PoolConnectionProxy) -> list[Connection]:
            found = await runner.fetchval(
                "SELECT 1 FROM core.workspaces WHERE id = $1 FOR NO KEY UPDATE", workspace
            )
            if found is None:
                raise missing("workspace")
            rows = await runner.fetch(
                "SELECT id FROM core.connections WHERE workspace_id = $1"
                " ORDER BY position, created_at, id FOR UPDATE",
                workspace,
            )
            current = [row["id"] for row in rows]
            # Read after the workspace lock, so a reorder that just finished is included.
            if seen is not None and list(seen) != current:
                raise ApiError(
                    409,
                    "CONNECTION_ORDER_CHANGED",
                    "The connections changed while you were looking, so this order was not"
                    " saved. Check the list and try again.",
                )
            existing = set(current)
            if wanted - existing:
                raise missing("connection")
            if existing - wanted:
                raise invalid("List every connection in the workspace in the new order.")
            if ordered:
                await runner.execute(
                    "UPDATE core.connections AS c"
                    " SET position = (ordered.position - 1)::integer, updated_at = now()"
                    " FROM unnest($2::uuid[]) WITH ORDINALITY AS ordered(id, position)"
                    " WHERE c.workspace_id = $1 AND c.id = ordered.id",
                    workspace,
                    ordered,
                )
            updated = await runner.fetch(
                f"SELECT {_COLUMNS} FROM core.connections WHERE workspace_id = $1"  # noqa: S608
                " ORDER BY position, created_at, id",
                workspace,
            )
            return [_row(row) for row in updated]

        if conn is not None:
            return await apply(conn)
        async with self._pool.acquire() as own, own.transaction():
            return await apply(own)

    async def secret_for(self, workspace: str, connection_id: uuid.UUID) -> str:
        """The provider key, decrypted for server use only."""
        cipher = self._cipher()
        credential = await self._pool.fetchval(
            "SELECT credential FROM core.connections WHERE workspace_id = $1 AND id = $2",
            workspace,
            connection_id,
        )
        if credential is None:
            raise missing("connection")
        try:
            return cipher.decrypt(str(credential).encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            raise ApiError(
                503,
                "CONNECTIONS_UNAVAILABLE",
                "A stored provider key cannot be read on this server.",
            ) from exc

    async def serving(self, workspace: str) -> list[tuple[Connection, str]]:
        """Enabled connections and their keys, in the order the workspace put them."""
        rows = await self._pool.fetch(
            f"SELECT {_COLUMNS}, credential FROM core.connections"  # noqa: S608 - fixed columns
            " WHERE workspace_id = $1 AND enabled ORDER BY position, created_at, id",
            workspace,
        )
        cipher = self._cipher()
        found: list[tuple[Connection, str]] = []
        for row in rows:
            try:
                key = cipher.decrypt(str(row["credential"]).encode("ascii")).decode("utf-8")
            except (InvalidToken, ValueError) as exc:
                raise ApiError(
                    503,
                    "CONNECTIONS_UNAVAILABLE",
                    "A stored provider key cannot be read on this server.",
                ) from exc
            found.append((_row(row), key))
        return found


def auth_headers(provider: Provider, api_key: str) -> dict[str, str]:
    """Headers a provider needs for a request, including its key. Never logged."""
    if provider.auth == "anthropic":
        return {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    # Every base URL here is called in the OpenAI way, Google's /v1beta/openai included: the key
    # goes once, as a Bearer token. Google's native list takes x-goog-api-key (see refresh.py).
    return {"Authorization": f"Bearer {api_key}"}
