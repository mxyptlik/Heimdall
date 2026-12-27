"""Who may do what: API keys, people, workspaces, invitations and request limits.

Secrets are random and stored only as hashes. Every lookup names the workspace, and
anything outside it is reported as missing, so one workspace cannot probe another.
"""

import hashlib
import logging
import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal

import asyncpg

from .connection_policy import ConnectionTarget, ConnectionTargetError, read_targets
from .db import Database
from .errors import ApiError
from .secret import mistyped

log = logging.getLogger(__name__)
Role = Literal["owner", "admin", "developer", "viewer"]
MANAGES_KEYS = ("owner", "admin", "developer")
MANAGES_PEOPLE = ("owner", "admin")
LOGIN_HOURS = 12
IDLE_HOURS = 2
"""A sign-in nobody uses for this long ends early, in case the computer was left open."""
INVITATION_DAYS = 7
INVITATIONS_A_DAY = 50
SIGN_UPS_A_DAY = 100
"""For the whole server, because each new workspace can spend the operator's money."""
SIGN_UP_AGAIN_DAYS = 30
"""How long someone who was given a workspace waits for another, even after deleting it all."""


@dataclass(frozen=True)
class Person:
    account_id: uuid.UUID
    email: str


@dataclass(frozen=True)
class Identity:
    """Who the sign-in provider says this is, already verified."""

    issuer: str
    subject: str
    email: str
    owns_email: bool
    """Whether the provider vouches that this person controls the address today."""


@dataclass(frozen=True)
class Key:
    """A working API key."""

    id: uuid.UUID
    workspace: str
    access: str = "full"
    models: frozenset[str] = frozenset()
    """The only models it may use. Empty means whatever its workspace allows."""
    requests_per_minute: int | None = None
    connection_targets: tuple[ConnectionTarget, ...] = ()
    """The only provider/provider_group targets it may use. Empty means inherit."""

    @property
    def sees(self) -> uuid.UUID | None:
        """The only key whose requests it may see, or None if it may see them all."""
        return self.id if self.access == "call" else None


@dataclass(frozen=True)
class Limits:
    cap_nanos: int
    requests_per_minute: int
    concurrent_requests: int


def digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


def missing(what: str) -> ApiError:
    return ApiError(404, "NOT_FOUND", f"There is no such {what}.")


def _forbidden(message: str) -> ApiError:
    return ApiError(403, "FORBIDDEN", message)


def suspended() -> ApiError:
    return ApiError(403, "WORKSPACE_SUSPENDED", "This workspace is suspended.")


def unauthenticated() -> ApiError:
    return ApiError(401, "UNAUTHENTICATED", "A valid API key is required.")


def _key_targets(value: Any) -> tuple[ConnectionTarget, ...]:
    try:
        return read_targets(value)
    except ConnectionTargetError as exc:
        raise ApiError(
            403, "KEY_HAS_NO_CONNECTION", "This key's saved connection targets are not valid."
        ) from exc


class Access:
    def __init__(self, pool: Database) -> None:
        self._pool = pool

    # --- Programs, by API key --------------------------------------------------------------

    async def set_environment(self, workspace: str, limits: Limits, api_key: str) -> None:
        """Make the workspace and key named in the settings match them. A suspension stays."""
        if mistyped(api_key):
            raise RuntimeError("HEIMDALL_API_KEY looks like a Heimdall key but was mistyped")
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            await conn.execute(
                "INSERT INTO core.workspaces"
                " (id, name, cap_nanos, requests_per_minute, concurrent_requests)"
                " VALUES ($1, $1, $2, $3, $4) ON CONFLICT (id) DO UPDATE"
                " SET cap_nanos = excluded.cap_nanos,"
                " requests_per_minute = excluded.requests_per_minute,"
                " concurrent_requests = excluded.concurrent_requests",
                workspace,
                limits.cap_nanos,
                limits.requests_per_minute,
                limits.concurrent_requests,
            )
            await conn.execute(
                "UPDATE core.api_keys SET revoked_at = now()"
                " WHERE environment AND revoked_at IS NULL AND workspace_id = $1 AND digest <> $2",
                workspace,
                digest(api_key),
            )
            ours = await conn.fetchval(
                "INSERT INTO core.api_keys"
                " (workspace_id, name, digest, ending, environment, access)"
                " VALUES ($1, 'Set by HEIMDALL_API_KEY', $2, $3, true, 'full') ON CONFLICT (digest)"
                " DO UPDATE SET revoked_at = NULL WHERE core.api_keys.environment"
                " AND core.api_keys.workspace_id = excluded.workspace_id RETURNING 1",
                workspace,
                digest(api_key),
                api_key[-4:],
            )
            if ours is None:  # moving it would charge one workspace for another's calls
                raise RuntimeError("HEIMDALL_API_KEY already belongs to another workspace")

    async def workspace_for(self, api_key: str) -> str:
        return (await self.key_for(api_key)).workspace

    async def key_for(self, api_key: str) -> Key:
        if mistyped(api_key):
            raise unauthenticated()
        row = await self._pool.fetchrow(
            "SELECT k.id, k.workspace_id, k.access, k.models, k.requests_per_minute,"
            " k.connection_targets, w.status,"
            " k.paused_at IS NOT NULL AS paused,"
            " coalesce(k.last_used_at < now() - interval '1 minute', true) AS stale"
            " FROM core.api_keys k JOIN core.workspaces w ON w.id = k.workspace_id"
            " WHERE (k.digest = $1 OR (k.old_digest = $1 AND k.old_until > now()))"
            " AND k.revoked_at IS NULL"
            " AND (k.expires_at IS NULL OR k.expires_at > now())",
            digest(api_key),
        )
        if row is None:
            raise unauthenticated()
        if row["status"] != "active":
            raise suspended()
        if row["paused"]:
            raise ApiError(403, "KEY_PAUSED", "This key is paused.")
        if row["stale"]:
            await self._pool.execute(
                "UPDATE core.api_keys SET last_used_at = now() WHERE id = $1", row["id"]
            )
        return Key(
            row["id"],
            str(row["workspace_id"]),
            row["access"],
            frozenset(row["models"]),
            row["requests_per_minute"],
            _key_targets(row["connection_targets"]),
        )

    async def admit_key(self, api_key: str) -> Key:
        """Find a key that may call models and count this request, all in one statement.

        The workspace's row is locked before the key's. Both per-minute counts happen only
        when both limits allow it, so a refusal leaves neither count changed.
        """
        if mistyped(api_key):
            raise unauthenticated()
        row = await self._pool.fetchrow("SELECT * FROM core.admit_key($1)", digest(api_key))
        if row is None:
            raise unauthenticated()
        if row["status"] != "active":
            raise suspended()
        if row["paused"]:
            raise ApiError(403, "KEY_PAUSED", "This key is paused.")
        if row["access"] == "read":
            raise ApiError(403, "KEY_ONLY_READS", "This key can only read the log of requests.")
        if not row["admitted"]:
            raise ApiError(
                429,
                "TOO_MANY_REQUESTS",
                "Too many requests this minute.",
                retry_after=row["wait"],
            )
        return Key(
            row["id"],
            str(row["workspace_id"]),
            row["access"],
            frozenset(row["models"]),
            row["requests_per_minute"],
            _key_targets(row["connection_targets"]),
        )

    # --- People ----------------------------------------------------------------------------

    async def sign_in(
        self, who: Identity, sign_up: Limits | None = None, old_login: str = ""
    ) -> str:
        """Find or create the person, accept their invitations, and return a login secret.

        An account is made only once the provider has shown they control the address, so nobody
        can claim one first. They must be invited, unless `sign_up` gives the limits of a
        workspace of their own. `old_login` is what this browser used before, which ends.
        """
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            if sign_up is not None:  # One at a time, so nobody gets two workspaces.
                await conn.execute("SELECT pg_advisory_xact_lock(hashtext('heimdall sign-up'))")
            account = await conn.fetchval(
                "UPDATE core.accounts SET email = $3 WHERE issuer = $1 AND subject = $2"
                " RETURNING id",
                who.issuer,
                who.subject,
                who.email,
            )
            invited = []
            if who.owns_email:
                invited = await conn.fetch(
                    "DELETE FROM core.invitations WHERE email = $1 AND expires_at > now()"
                    " RETURNING workspace_id, role",
                    who.email,
                )
            if account is None and not invited:
                # The same person may have finished signing in elsewhere while this waited.
                account = await conn.fetchval(
                    "SELECT id FROM core.accounts WHERE issuer = $1 AND subject = $2",
                    who.issuer,
                    who.subject,
                )
            new = account is None
            if new:
                if not invited and not (sign_up and who.owns_email):
                    raise ApiError(
                        403, "NOT_INVITED", "This address has no invitation. Ask a workspace owner."
                    )
                account = await conn.fetchval(
                    "INSERT INTO core.accounts (issuer, subject, email) VALUES ($1, $2, $3)"
                    " ON CONFLICT (issuer, subject) DO UPDATE SET email = excluded.email"
                    " RETURNING id",
                    who.issuer,
                    who.subject,
                    who.email,
                )
            for row in invited:  # an invitation never changes an existing member's role
                await conn.execute(
                    "INSERT INTO core.members (workspace_id, account_id, role)"
                    " VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
                    row["workspace_id"],
                    account,
                    row["role"],
                )
            if sign_up is not None and who.owns_email:
                await self._own_workspace(conn, account, who, sign_up, new=new)
            await conn.execute("DELETE FROM core.logins WHERE digest = $1", digest(old_login))
            secret = secrets.token_urlsafe(32)
            await conn.execute(
                "INSERT INTO core.logins (digest, account_id, expires_at)"
                " VALUES ($1, $2, now() + make_interval(hours => $3))",
                digest(secret),
                account,
                LOGIN_HOURS,
            )
        return secret

    @staticmethod
    async def _own_workspace(
        conn: asyncpg.pool.PoolConnectionProxy,
        account: uuid.UUID,
        who: Identity,
        limits: Limits,
        *,
        new: bool,
    ) -> None:
        """Give someone who is in no workspace one of their own."""
        if await conn.fetchval("SELECT 1 FROM core.members WHERE account_id = $1", account):
            return
        today = await conn.fetchval(
            "SELECT count(*) FROM core.sign_ups WHERE at > now() - interval '1 day'"
        )
        if today >= SIGN_UPS_A_DAY:
            raise ApiError(
                429, "TOO_MANY_SIGN_UPS", "Many people signed up today. Try again tomorrow."
            )
        first = await conn.fetchval(
            "INSERT INTO core.sign_ups (person) VALUES ($1) ON CONFLICT DO NOTHING RETURNING 1",
            digest(f"{who.issuer}\n{who.subject}"),
        )
        if first is None:
            if new:
                raise ApiError(
                    403,
                    "SIGNED_UP_RECENTLY",
                    f"You had a workspace here in the last {SIGN_UP_AGAIN_DAYS} days.",
                )
            return
        workspace = f"ws_{secrets.token_hex(8)}"
        await conn.execute(
            "INSERT INTO core.workspaces"
            " (id, name, cap_nanos, requests_per_minute, concurrent_requests)"
            " VALUES ($1, $2, $3, $4, $5)",
            workspace,
            f"{who.email.partition('@')[0]}'s workspace",
            limits.cap_nanos,
            limits.requests_per_minute,
            limits.concurrent_requests,
        )
        await conn.execute(
            "INSERT INTO core.members (workspace_id, account_id, role) VALUES ($1, $2, 'owner')",
            workspace,
            account,
        )

    async def person(self, login: str) -> Person:
        row = await self._pool.fetchrow(
            "SELECT a.id, a.email, l.used_at < now() - interval '1 minute' AS stale"
            " FROM core.logins l JOIN core.accounts a ON a.id = l.account_id WHERE l.digest = $1"
            " AND l.expires_at > now() AND l.used_at > now() - make_interval(hours => $2)",
            digest(login),
            IDLE_HOURS,
        )
        if row is None:
            raise ApiError(401, "UNAUTHENTICATED", "Please sign in.")
        if row["stale"]:
            await self._pool.execute(
                "UPDATE core.logins SET used_at = now() WHERE digest = $1", digest(login)
            )
        return Person(row["id"], row["email"])

    async def sign_out(self, login: str, *, everywhere: bool) -> None:
        await self._pool.execute(
            "DELETE FROM core.logins WHERE digest = $1 OR ($2 AND account_id ="
            " (SELECT account_id FROM core.logins WHERE digest = $1 AND expires_at > now()))",
            digest(login),
            everywhere,
        )

    async def workspaces(self, person: Person) -> list[dict[str, Any]]:
        rows = await self._pool.fetch(
            "SELECT w.id, w.name, w.status, m.role FROM core.members m"
            " JOIN core.workspaces w ON w.id = m.workspace_id"
            " WHERE m.account_id = $1 ORDER BY w.created_at, w.id",
            person.account_id,
        )
        return [dict(r) for r in rows]

    async def _role(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        person: Person,
        workspace: str,
        allowed: tuple[str, ...] | None = None,
        *,
        grants: bool = False,
    ) -> str:
        """The person's role. Locks the workspace, so checks and changes cannot interleave."""
        status = await conn.fetchval(
            "SELECT status FROM core.workspaces WHERE id = $1 FOR NO KEY UPDATE", workspace
        )
        role = await conn.fetchval(
            "SELECT role FROM core.members WHERE workspace_id = $1 AND account_id = $2",
            workspace,
            person.account_id,
        )
        if role is None:
            raise missing("workspace")
        if allowed is not None and role not in allowed:
            raise _forbidden("Your role in this workspace does not allow that.")
        if grants and status != "active":
            raise suspended()
        return str(role)

    @asynccontextmanager
    async def as_member(
        self,
        person: Person,
        workspace: str,
        allowed: tuple[str, ...] | None = None,
        *,
        grants: bool = False,
    ) -> AsyncIterator[tuple[asyncpg.pool.PoolConnectionProxy, str]]:
        """A transaction in which the person holds one of these roles and cannot lose it."""
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            yield conn, await self._role(conn, person, workspace, allowed, grants=grants)

    async def workspace(self, person: Person, workspace: str) -> dict[str, Any]:
        row = await self._pool.fetchrow(
            "SELECT w.*, m.role FROM core.members m JOIN core.workspaces w"
            " ON w.id = m.workspace_id WHERE w.id = $1 AND m.account_id = $2",
            workspace,
            person.account_id,
        )
        if row is None:
            raise missing("workspace")
        return dict(row)

    async def rename(self, person: Person, workspace: str, name: str) -> None:
        async with self.as_member(person, workspace, MANAGES_PEOPLE) as (conn, _):
            await conn.execute(
                "UPDATE core.workspaces SET name = $2 WHERE id = $1", workspace, name
            )

    async def set_own_limit(self, person: Person, workspace: str, nanos: int | None) -> None:
        """The workspace's limit for its own provider keys. It never touches the cap."""
        async with self.as_member(person, workspace, MANAGES_PEOPLE) as (conn, _):
            await conn.execute(
                "UPDATE core.workspaces SET own_cap_nanos = $2 WHERE id = $1", workspace, nanos
            )
        log.info("own-key limit changed for workspace %s by %s", workspace, person.account_id)

    # --- Members and invitations -------------------------------------------------------------

    async def members(self, person: Person, workspace: str) -> dict[str, Any]:
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            role = await self._role(conn, person, workspace)
            members = await conn.fetch(
                "SELECT a.id, a.email, m.role FROM core.members m"
                " JOIN core.accounts a ON a.id = m.account_id"
                " WHERE m.workspace_id = $1 ORDER BY m.created_at, a.id",
                workspace,
            )
            invited = []
            if role in MANAGES_PEOPLE:
                invited = await conn.fetch(
                    "SELECT email, role, expires_at FROM core.invitations"
                    " WHERE workspace_id = $1 AND expires_at > now() ORDER BY email",
                    workspace,
                )
        return {"members": [dict(m) for m in members], "invited": [dict(i) for i in invited]}

    async def invite(self, person: Person, workspace: str, email: str, role: Role) -> str:
        """Record an invitation. Returns the workspace's name, for the email."""
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            own = await self._role(conn, person, workspace, MANAGES_PEOPLE, grants=True)
            earlier = await conn.fetchval(
                "SELECT role FROM core.invitations WHERE workspace_id = $1 AND email = $2",
                workspace,
                email,
            )
            if own != "owner" and "owner" in (role, earlier):
                raise _forbidden("Only an owner can invite an owner.")
            name = await conn.fetchval(
                "UPDATE core.workspaces SET invite_day = current_date, invites_sent ="
                " CASE WHEN invite_day = current_date THEN invites_sent + 1 ELSE 1 END"
                " WHERE id = $1 AND (invite_day <> current_date OR invites_sent < $2)"
                " RETURNING name",
                workspace,
                INVITATIONS_A_DAY,
            )
            if name is None:
                raise ApiError(
                    429, "TOO_MANY_INVITATIONS", "This workspace has sent today's 50 invitations."
                )
            await self._invite(conn, workspace, email, role, person.account_id)
        return str(name)

    @staticmethod
    async def _invite(
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        email: str,
        role: Role,
        by: uuid.UUID | None,
    ) -> None:
        await conn.execute(
            "INSERT INTO core.invitations (workspace_id, email, role, invited_by, expires_at)"
            " VALUES ($1, $2, $3, $4, now() + make_interval(days => $5))"
            " ON CONFLICT (workspace_id, email) DO UPDATE SET role = excluded.role,"
            " invited_by = excluded.invited_by, expires_at = excluded.expires_at",
            workspace,
            email,
            role,
            by,
            INVITATION_DAYS,
        )

    async def cancel_invitation(self, person: Person, workspace: str, email: str) -> None:
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            own = await self._role(conn, person, workspace, MANAGES_PEOPLE)
            role = await conn.fetchval(
                "SELECT role FROM core.invitations WHERE workspace_id = $1 AND email = $2",
                workspace,
                email,
            )
            if role is None:
                raise missing("invitation")
            if role == "owner" and own != "owner":
                raise _forbidden("Only an owner can cancel an owner's invitation.")
            await conn.execute(
                "DELETE FROM core.invitations WHERE workspace_id = $1 AND email = $2",
                workspace,
                email,
            )

    async def _change(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        person: Person,
        workspace: str,
        target: uuid.UUID,
        role: Role | None,
    ) -> None:
        """Check that a person may give a member this role, or remove them."""
        leaving = role is None and target == person.account_id
        own = await self._role(conn, person, workspace, None if leaving else MANAGES_PEOPLE)
        current = await conn.fetchval(
            "SELECT role FROM core.members WHERE workspace_id = $1 AND account_id = $2",
            workspace,
            target,
        )
        if current is None:
            raise missing("member")
        if own != "owner" and "owner" in (current, role):
            raise _forbidden("Only an owner can change or name an owner.")
        if current == "owner" and role != "owner":
            owners = await conn.fetchval(
                "SELECT count(*) FROM core.members WHERE workspace_id = $1 AND role = 'owner'",
                workspace,
            )
            if owners <= 1:
                raise ApiError(409, "LAST_OWNER", "Name another owner first.")

    async def set_role(self, person: Person, workspace: str, target: uuid.UUID, role: Role) -> None:
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            await self._change(conn, person, workspace, target, role)
            await conn.execute(
                "UPDATE core.members SET role = $3 WHERE workspace_id = $1 AND account_id = $2",
                workspace,
                target,
                role,
            )
            if role not in MANAGES_PEOPLE:
                await self._withdraw(conn, workspace, target)
            elif role != "owner":  # An owner they invited could make them an owner again.
                await self._withdraw(conn, workspace, target, only="owner")

    @staticmethod
    async def _withdraw(
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        target: uuid.UUID,
        only: Role | None = None,
    ) -> None:
        """Cancel invitations sent by or to someone, which could undo the change just made."""
        await conn.execute(
            "DELETE FROM core.invitations WHERE workspace_id = $1 AND (invited_by = $2"
            " OR email = (SELECT email FROM core.accounts WHERE id = $2))"
            " AND ($3::text IS NULL OR role = $3)",
            workspace,
            target,
            only,
        )

    async def remove(self, person: Person, workspace: str, target: uuid.UUID) -> list[str]:
        """Remove a member with their open invitations and keys. Returns the revoked keys' names."""
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            await self._change(conn, person, workspace, target, None)
            return await self.take_out(conn, workspace, target, by=person.account_id)

    async def take_out(
        self,
        conn: asyncpg.pool.PoolConnectionProxy,
        workspace: str,
        target: uuid.UUID,
        *,
        by: uuid.UUID,
    ) -> list[str]:
        """The removal itself, once it is known to be allowed."""
        await self._withdraw(conn, workspace, target)
        await conn.execute(
            "DELETE FROM core.members WHERE workspace_id = $1 AND account_id = $2",
            workspace,
            target,
        )
        rows = await conn.fetch(
            "WITH gone AS (UPDATE core.api_keys SET revoked_at = now()"
            "  WHERE workspace_id = $1 AND created_by = $2 AND revoked_at IS NULL"
            "  RETURNING id, name), noted AS (INSERT INTO core.key_events"
            "  (workspace_id, key_id, account_id, what) SELECT $1, id, $3, 'revoked' FROM gone)"
            " SELECT name FROM gone",
            workspace,
            target,
            by,
        )
        return sorted(r["name"] for r in rows)

    # --- The operator, who pays the provider ---------------------------------------------------

    async def create_workspace(self, name: str, owner_email: str, limits: Limits) -> str:
        workspace = f"ws_{secrets.token_hex(8)}"
        async with self._pool.acquire(timeout=10) as conn, conn.transaction():
            await conn.execute(
                "INSERT INTO core.workspaces"
                " (id, name, cap_nanos, requests_per_minute, concurrent_requests)"
                " VALUES ($1, $2, $3, $4, $5)",
                workspace,
                name,
                limits.cap_nanos,
                limits.requests_per_minute,
                limits.concurrent_requests,
            )
            await self._invite(conn, workspace, owner_email, "owner", None)
        return workspace

    async def all_workspaces(self) -> list[dict[str, Any]]:
        return [
            dict(r)
            for r in await self._pool.fetch(
                "SELECT * FROM core.workspaces WHERE deleted_at IS NULL ORDER BY created_at, id"
            )
        ]

    async def change_workspace(
        self,
        workspace: str,
        status: str | None,
        cap_nanos: int | None,
        requests_per_minute: int | None,
        concurrent_requests: int | None,
    ) -> None:
        found = await self._pool.fetchval(
            "UPDATE core.workspaces SET status = coalesce($2, status),"
            " cap_nanos = coalesce($3, cap_nanos),"
            " requests_per_minute = coalesce($4, requests_per_minute),"
            " concurrent_requests = coalesce($5, concurrent_requests)"
            " WHERE id = $1 AND deleted_at IS NULL RETURNING 1",
            workspace,
            status,
            cap_nanos,
            requests_per_minute,
            concurrent_requests,
        )
        if found is None:
            raise missing("workspace")

    async def tidy(self) -> None:
        await self._pool.batched(
            "DELETE FROM core.logins WHERE ctid = ANY(ARRAY(SELECT ctid FROM core.logins"
            " WHERE expires_at <= now()"
            " OR used_at <= now() - make_interval(hours => $1) LIMIT $2))",
            IDLE_HOURS,
        )
        await self._pool.batched(
            "DELETE FROM core.invitations WHERE ctid = ANY(ARRAY("
            "SELECT ctid FROM core.invitations WHERE expires_at <= now() LIMIT $1))"
        )
