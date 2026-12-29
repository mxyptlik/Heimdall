"""Deleting a workspace or an account.

Both work at once for the people concerned: nobody can get in and no key works. A workspace's log
is erased a little later, because calls still running, or whose real cost is still being asked
for, need their rows. Neither can be undone.
"""

from .access import SIGN_UP_AGAIN_DAYS, Access, Person
from .db import Database
from .errors import ApiError, invalid

_ERASE = (
    "DELETE FROM core.outcomes o USING core.requests r"
    " WHERE r.id = o.request_id AND r.workspace_id = $1",
    # These would go with their request or workspace all the same, as under an older server.
    "DELETE FROM core.judgements WHERE workspace_id = $1",
    "DELETE FROM core.judge_skips WHERE workspace_id = $1",
    "DELETE FROM core.judge_budget WHERE workspace_id = $1",
    "DELETE FROM core.attempts WHERE workspace_id = $1",
    "DELETE FROM core.requests WHERE workspace_id = $1",
    "DELETE FROM core.sessions WHERE workspace_id = $1",
    "DELETE FROM core.session_connections WHERE workspace_id = $1",
    "DELETE FROM core.tasks WHERE workspace_id = $1",
    "DELETE FROM core.key_events WHERE workspace_id = $1",
    "DELETE FROM core.connections WHERE workspace_id = $1",
    "DELETE FROM core.api_keys WHERE workspace_id = $1",
    "DELETE FROM core.preferences WHERE workspace_id = $1",
    "DELETE FROM core.invitations WHERE workspace_id = $1",
    "DELETE FROM core.members WHERE workspace_id = $1",
    "DELETE FROM core.workspaces WHERE id = $1",
)


async def delete_workspace(access: Access, person: Person, workspace: str, typed: str) -> None:
    async with access.as_member(person, workspace, ("owner",)) as (conn, _):
        name = await conn.fetchval("SELECT name FROM core.workspaces WHERE id = $1", workspace)
        if typed.strip() != name:
            raise invalid("Type the workspace's name exactly to delete it.")
        if await conn.fetchval(
            "SELECT 1 FROM core.api_keys WHERE workspace_id = $1 AND environment"
            " AND revoked_at IS NULL",
            workspace,
        ):
            raise ApiError(
                409, "SET_BY_ENVIRONMENT", "This workspace is part of the server's own settings."
            )
        await conn.execute(
            "UPDATE core.workspaces SET status = 'suspended', deleted_at = now() WHERE id = $1",
            workspace,
        )
        await conn.execute(
            "UPDATE core.api_keys SET revoked_at = now()"
            " WHERE workspace_id = $1 AND revoked_at IS NULL",
            workspace,
        )
        await conn.execute("DELETE FROM core.invitations WHERE workspace_id = $1", workspace)
        await conn.execute("DELETE FROM core.members WHERE workspace_id = $1", workspace)


async def delete_account(access: Access, pool: Database, person: Person, typed: str) -> None:
    """Their keys stop working. The requests those keys made stay in their workspaces' logs."""
    if typed.strip().lower() != person.email.lower():
        raise invalid("Type your email address exactly to delete your account.")
    me = person.account_id
    async with pool.acquire(timeout=10) as conn, conn.transaction():
        # Nobody can add them to a workspace from here on.
        await conn.execute("SELECT 1 FROM core.accounts WHERE id = $1 FOR UPDATE", me)
        rows = await conn.fetch(
            "SELECT w.id, w.name FROM core.workspaces w JOIN core.members m"
            " ON m.workspace_id = w.id AND m.account_id = $1 ORDER BY w.id"
            " FOR NO KEY UPDATE OF w",
            me,
        )
        ids = [r["id"] for r in rows]
        alone = await conn.fetch(
            "SELECT workspace_id FROM core.members WHERE workspace_id = ANY($1) AND role = 'owner'"
            " GROUP BY workspace_id HAVING count(*) = 1 AND bool_or(account_id = $2)",
            ids,
            me,
        )
        if alone:
            stuck = {r["workspace_id"] for r in alone}
            names = ", ".join(sorted(r["name"] for r in rows if r["id"] in stuck))
            raise ApiError(
                409,
                "LAST_OWNER",
                f"You are the only owner of {names}. Delete it or name another owner first.",
            )
        for workspace in ids:
            await access.take_out(conn, workspace, me, by=me)
        for forget in (
            "UPDATE core.connections SET created_by = NULL WHERE created_by = $1",
            "UPDATE core.api_keys SET created_by = NULL WHERE created_by = $1",
            "UPDATE core.key_events SET account_id = NULL WHERE account_id = $1",
            "UPDATE core.preferences SET updated_by = NULL WHERE updated_by = $1",
            "UPDATE core.preferences SET judge_by = NULL WHERE judge_by = $1",
            "DELETE FROM core.invitations WHERE invited_by = $1"
            " OR email = (SELECT email FROM core.accounts WHERE id = $1)",
            "DELETE FROM core.logins WHERE account_id = $1",
            "DELETE FROM core.accounts WHERE id = $1",
        ):
            await conn.execute(forget, me)


async def erase_deleted(pool: Database) -> None:
    """Erase deleted workspaces that no call needs any more. Costs are looked up for 24 hours."""
    await pool.batched(
        "DELETE FROM core.sign_ups WHERE ctid = ANY(ARRAY(SELECT ctid FROM core.sign_ups"
        " WHERE at < now() - make_interval(days => $1) LIMIT $2))",
        SIGN_UP_AGAIN_DAYS,
    )
    ready = await pool.fetch(
        "SELECT id FROM core.workspaces w WHERE deleted_at < now() - interval '5 minutes'"
        " AND NOT EXISTS (SELECT 1 FROM core.requests r"
        "  WHERE r.workspace_id = w.id AND r.state = 'running')"
        " AND NOT EXISTS (SELECT 1 FROM core.attempts a WHERE a.workspace_id = w.id"
        "  AND (a.state = 'held' OR a.state = 'unknown' AND a.provider_request_id IS NOT NULL"
        "   AND coalesce(a.finished_at, a.created_at) > now() - interval '25 hours')) LIMIT 5"
    )
    for row in ready:
        async with pool.acquire(timeout=10) as conn, conn.transaction():
            for statement in _ERASE:
                await conn.execute(statement, row["id"], timeout=300)
