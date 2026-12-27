"""Routes for people and the operator. Programs with API keys cannot use them."""

import hmac
import re
import uuid
from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Mapping, Sequence, Set
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Any, Literal, overload

import asyncpg
from fastapi import APIRouter, Cookie, Depends, Header, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .access import LOGIN_HOURS, Access, Limits, Person, Role
from .books import BUSY_RETRY_S, DB_ERRORS
from .caller import bearer
from .config import Settings
from .connection_routes import connection_routes
from .connections import ConnectionStore
from .errors import ApiError, invalid
from .evidence import evidence_routes
from .judge import judge_routes
from .keys import key_routes
from .leaving import delete_account, delete_workspace
from .ledger import Ledger
from .logs import log_routes
from .mail import Mailer
from .model_tree import catalog_tree_route
from .money import MAX_CAP_NANOS, nanos_to_usd, usd_to_nanos
from .plan_usage import PlanUsageStore
from .preferences import PreferenceStore, operator_preference_routes, preference_routes
from .signin import SignIn, SignInSettings
from .usage import usage_routes
from .workspace_models import workspace_model_routes

# Plain addresses only. Lists, comments, quotes and encoded words could hide further addresses.
_EMAIL = re.compile(
    r"[a-z0-9!#$%&'*+/^_`{|}~-]+(\.[a-z0-9!#$%&'*+/^_`{|}~-]+)*"
    r"@[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*"
)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
PerMinute = Annotated[int, Field(ge=1, le=100_000)]
AtOnce = Annotated[int, Field(ge=1, le=10_000)]


class _CurrentCards(Sequence[Mapping[str, Any]]):
    """The cards as they are now, for routes that keep hold of what they were given."""

    def __init__(self, wishes: "Wishes") -> None:
        self._wishes = wishes

    def __len__(self) -> int:
        return len(self._wishes.cards)

    @overload
    def __getitem__(self, index: int) -> Mapping[str, Any]: ...
    @overload
    def __getitem__(self, index: slice) -> Sequence[Mapping[str, Any]]: ...
    def __getitem__(self, index: int | slice) -> Mapping[str, Any] | Sequence[Mapping[str, Any]]:
        return self._wishes.cards[index]

    def __iter__(self) -> Iterator[Mapping[str, Any]]:
        return iter(self._wishes.cards)


class _CurrentNames(Set[str]):
    """The ids of the cards as they are now."""

    def __init__(self, wishes: "Wishes") -> None:
        self._wishes = wishes
        self._cards: Sequence[Mapping[str, Any]] | None = None
        self._found: frozenset[str] = frozenset()

    def _now(self) -> frozenset[str]:
        if (cards := self._wishes.cards) is not self._cards:
            self._cards, self._found = cards, frozenset(str(c["model_id"]) for c in cards)
        return self._found

    @classmethod
    def _from_iterable[T](cls, it: Iterable[T]) -> frozenset[T]:
        return frozenset(it)

    def __contains__(self, name: object) -> bool:
        return name in self._now()

    def __iter__(self) -> Iterator[str]:
        return iter(self._now())

    def __len__(self) -> int:
        return len(self._now())


@dataclass
class Wishes:
    """What the routes for choosing models need."""

    store: Callable[[], PreferenceStore]
    cards: Sequence[Mapping[str, Any]]
    others: frozenset[str] = frozenset()
    """Further models that can be blocked."""
    public: Sequence[Mapping[str, Any]] | None = None
    """The public model list, when it shows fewer than `cards`."""

    def reload(
        self,
        cards: Sequence[Mapping[str, Any]],
        others: frozenset[str],
        public: Sequence[Mapping[str, Any]] | None = None,
    ) -> None:
        """Every route made from this reads the new cards from its next request on."""
        self.cards, self.others, self.public = cards, others, public

    def shown(self) -> Sequence[Mapping[str, Any]]:
        return self.cards if self.public is None else self.public


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Invitation(Body):
    email: str
    role: Role = "developer"


class Rename(Body):
    name: Name


class OwnLimit(Body):
    limit_usd: Annotated[str, Field(max_length=32)] | None
    """What the workspace's own provider keys may cost in all. Null takes the limit away."""


class Confirm(Body):
    typed: Annotated[str, Field(max_length=300)]
    """The name or address of what is deleted, so that it is not done by accident."""


class RoleChange(Body):
    role: Role


class NewWorkspace(Body):
    name: Name
    owner_email: str
    cap_usd: str
    requests_per_minute: PerMinute | None = None
    concurrent_requests: AtOnce | None = None


class WorkspaceChange(Body):
    status: Literal["active", "suspended"] | None = None
    cap_usd: str | None = None
    requests_per_minute: PerMinute | None = None
    concurrent_requests: AtOnce | None = None


def _email(given: str) -> str:
    found = given.strip().lower()
    name, _, host = found.rpartition("@")
    if len(name) > 64 or len(host) > 255 or not _EMAIL.fullmatch(found):
        raise invalid("That is not an email address.")
    return found


def _cap(given: str) -> int:
    try:
        nanos = usd_to_nanos(given)
    except ValueError as exc:
        raise invalid("cap_usd must be an amount such as '25.00'.") from exc
    if not 0 <= nanos <= MAX_CAP_NANOS:
        raise invalid("cap_usd must be between 0 and 1000000.")
    return nanos


def _own_limit(given: str) -> int:
    try:
        nanos = usd_to_nanos(given)
    except ValueError as exc:
        raise invalid("limit_usd must be an amount such as '25.00'.") from exc
    if not 0 <= nanos <= MAX_CAP_NANOS:
        raise invalid("limit_usd must be between 0 and 1000000.")
    return nanos


def show_own_key(limit: int | None, held: int, counted: int) -> dict[str, str | None]:
    """What the workspace's own provider keys have cost, apart from the operator's cap."""
    left = None if limit is None else max(0, limit - held - counted)
    return {
        "limit": None if limit is None else nanos_to_usd(limit),
        "held": nanos_to_usd(held),
        "spent": nanos_to_usd(counted),
        "remaining": None if left is None else nanos_to_usd(left),
    }


def _show(row: dict[str, Any], own_key_spend: bool = False) -> dict[str, Any]:
    own = (
        {
            "own_key": show_own_key(
                row["own_cap_nanos"],
                row["own_held_nanos"],
                row["own_spent_nanos"] - row["own_covered_nanos"],
            )
        }
        if own_key_spend
        else {}
    )
    return {
        **own,
        "id": row["id"],
        "name": row["name"],
        "status": row["status"],
        "cap": nanos_to_usd(row["cap_nanos"]),
        # The cap's own totals: what the workspace's keys paid is not the operator's.
        "held": nanos_to_usd(row["held_nanos"] - row["own_held_nanos"]),
        "spent": nanos_to_usd(row["spent_nanos"] - row["own_spent_nanos"]),
        "requests_per_minute": row["requests_per_minute"],
        "concurrent_requests": row["concurrent_requests"],
        **({"role": row["role"]} if "role" in row else {}),
    }


@asynccontextmanager
async def database() -> AsyncIterator[None]:
    try:
        yield
    except asyncpg.DataError as exc:
        raise invalid("The request has text that cannot be stored.") from exc
    except DB_ERRORS as exc:
        raise ApiError(
            503, "DATABASE_UNAVAILABLE", "Please try again soon.", retry_after=BUSY_RETRY_S
        ) from exc


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def sign_in_routes(
    ours: SignInSettings,
    access: Callable[[], Access],
    sign_in: Callable[[], SignIn],
    ledger: Callable[[], Ledger],
    mailer: Mailer | None,
    wishes: Wishes | None,
    sign_up: Limits | None = None,
    connections: Callable[[], ConnectionStore] | None = None,
    plans: Callable[[], PlanUsageStore] | None = None,
    own_key_spend: bool = False,
) -> APIRouter:
    """`sign_up` is what the workspace of someone nobody invited may use, if they may join."""
    routes = APIRouter(dependencies=[Depends(_private)])
    secure = ours.public_url.startswith("https://")
    prefix = "__Host-" if secure else ""
    login_cookie, ticket_cookie = f"{prefix}heimdall", f"{prefix}heimdall-sign-in"

    def keep(response: Response, name: str, value: str, seconds: int) -> None:
        response.set_cookie(
            name, value, max_age=seconds, path="/", secure=secure, httponly=True, samesite="lax"
        )

    async def signed_in(
        request: Request,
        login: Annotated[str, Cookie(alias=login_cookie)] = "",
        origin: Annotated[str, Header()] = "",
    ) -> Person:
        # Another site can make a browser send the cookie, but cannot fake this header.
        if request.method not in ("GET", "HEAD") and origin != ours.public_url:
            raise ApiError(403, "WRONG_ORIGIN", "Changes must come from this site.")
        async with database():
            return await access().person(login)

    Me = Annotated[Person, Depends(signed_in)]

    def explain(exc: ApiError, accept: str) -> Response:
        """People get a page that says what went wrong; programs get the error itself."""
        if "text/html" not in accept:
            raise exc
        return RedirectResponse(
            f"/workspaces?problem={exc.code}", 303, {"Cache-Control": "no-store"}
        )

    @routes.get("/auth/sign-in")
    async def start(return_to: str = "/", accept: Annotated[str, Header()] = "") -> Response:
        try:
            url, ticket = await sign_in().start(return_to)
        except ApiError as exc:
            return explain(exc, accept)
        reply = RedirectResponse(url, 303, {"Cache-Control": "no-store"})
        keep(reply, ticket_cookie, ticket, 600)
        return reply

    @routes.get("/auth/callback")
    async def finish(
        state: str = "",
        code: str = "",
        ticket: Annotated[str, Cookie(alias=ticket_cookie)] = "",
        old_login: Annotated[str, Cookie(alias=login_cookie)] = "",
        accept: Annotated[str, Header()] = "",
    ) -> Response:
        try:
            if not state or not code or not ticket:
                raise invalid("Sign-in was not completed. Start again.")
            who, return_to = await sign_in().finish(ticket, state, code)
            async with database():
                secret = await access().sign_in(who, sign_up, old_login)
        except ApiError as exc:
            return explain(exc, accept)
        reply = RedirectResponse(return_to, 303, {"Cache-Control": "no-store"})
        keep(reply, ticket_cookie, "", 0)
        keep(reply, login_cookie, secret, LOGIN_HOURS * 3600)
        return reply

    @routes.post("/auth/sign-out", status_code=204)
    async def sign_out(
        me: Me,
        response: Response,
        everywhere: bool = False,
        login: Annotated[str, Cookie(alias=login_cookie)] = "",
    ) -> None:
        async with database():
            await access().sign_out(login, everywhere=everywhere)
        keep(response, login_cookie, "", 0)

    @routes.get("/auth/me")
    async def about_me(me: Me) -> dict[str, Any]:
        async with database():
            workspaces = await access().workspaces(me)
        return {"id": me.account_id, "email": me.email, "workspaces": workspaces}

    @routes.get("/v1/workspaces/{workspace}")
    async def show(workspace: str, me: Me) -> dict[str, Any]:
        async with database():
            return _show(await access().workspace(me, workspace), own_key_spend)

    @routes.patch("/v1/workspaces/{workspace}", status_code=204)
    async def rename(workspace: str, body: Rename, me: Me) -> None:
        async with database():
            await access().rename(me, workspace, body.name)

    if own_key_spend:

        @routes.put("/v1/workspaces/{workspace}/own-key-limit", status_code=204)
        async def own_key_limit(workspace: str, body: OwnLimit, me: Me) -> None:
            limit = None if body.limit_usd is None else _own_limit(body.limit_usd)
            async with database():
                await access().set_own_limit(me, workspace, limit)

    @routes.post("/v1/workspaces/{workspace}/delete", status_code=204)
    async def delete(workspace: str, body: Confirm, me: Me) -> None:
        async with database():
            await delete_workspace(access(), me, workspace, body.typed)

    @routes.post("/auth/delete-account", status_code=204)
    async def forget_me(body: Confirm, me: Me, response: Response) -> None:
        async with database():
            await delete_account(access(), ledger().pool, me, body.typed)
        keep(response, login_cookie, "", 0)

    @routes.get("/v1/workspaces/{workspace}/members")
    async def members(workspace: str, me: Me) -> dict[str, Any]:
        async with database():
            return await access().members(me, workspace)

    @routes.patch("/v1/workspaces/{workspace}/members/{member}", status_code=204)
    async def set_role(workspace: str, member: uuid.UUID, body: RoleChange, me: Me) -> None:
        async with database():
            await access().set_role(me, workspace, member, body.role)

    @routes.delete("/v1/workspaces/{workspace}/members/{member}")
    async def remove(workspace: str, member: uuid.UUID, me: Me) -> dict[str, Any]:
        """Their keys stop working too. The names say which programs need a new one."""
        async with database():
            return {"keys_revoked": await access().remove(me, workspace, member)}

    @routes.post("/v1/workspaces/{workspace}/invitations", status_code=201)
    async def invite(workspace: str, body: Invitation, me: Me) -> dict[str, bool]:
        """Says whether an email went out. If not, the inviter must pass on the link."""
        email = _email(body.email)
        async with database():
            name = await access().invite(me, workspace, email, body.role)
        sent = mailer is not None and await mailer.invite(email, name, body.role, me.email)
        return {"emailed": sent}

    @routes.delete("/v1/workspaces/{workspace}/invitations/{email}", status_code=204)
    async def cancel(workspace: str, email: str, me: Me) -> None:
        async with database():
            await access().cancel_invitation(me, workspace, _email(email))

    known = None if wishes is None else _CurrentNames(wishes)
    cards: Sequence[Mapping[str, Any]] = () if wishes is None else _CurrentCards(wishes)
    routes.include_router(
        key_routes(
            signed_in,
            access,
            known,
            preferences=None if wishes is None else wishes.store,
            cards=cards,
        )
    )
    routes.include_router(log_routes(signed_in, access, ledger))
    routes.include_router(usage_routes(signed_in, access, ledger))
    routes.include_router(evidence_routes(signed_in, access, ledger))
    if wishes is not None:
        routes.include_router(preference_routes(signed_in, access, wishes))
        routes.include_router(judge_routes(signed_in, access, wishes.store))
    if connections is not None:
        routes.include_router(connection_routes(signed_in, access, connections, plans, known))

    routes.include_router(
        catalog_tree_route(signed_in, cards if wishes is None else lambda: wishes.cards)
    )
    routes.include_router(workspace_model_routes(signed_in, access, cards))
    return routes


def operator_routes(
    settings: Settings,
    access: Callable[[], Access],
    mailer: Mailer | None,
    wishes: Wishes | None,
) -> APIRouter:
    async def operator(authorization: Annotated[str, Header()] = "") -> None:
        given = bearer(authorization).encode()
        if not hmac.compare_digest(given, settings.operator_key.encode()):
            raise ApiError(401, "UNAUTHENTICATED", "The operator key is required.")

    routes = APIRouter(
        prefix="/v1/operator/workspaces", dependencies=[Depends(operator), Depends(_private)]
    )

    @routes.get("")
    async def every() -> dict[str, Any]:
        async with database():
            every_one = await access().all_workspaces()
            return {"workspaces": [_show(w, settings.own_key_spend) for w in every_one]}

    @routes.post("", status_code=201)
    async def create(body: NewWorkspace) -> dict[str, str | bool]:
        email = _email(body.owner_email)
        limits = Limits(
            _cap(body.cap_usd),
            body.requests_per_minute or settings.requests_per_minute,
            body.concurrent_requests or settings.concurrent_requests,
        )
        async with database():
            made = await access().create_workspace(body.name, email, limits)
        sent = mailer is not None and await mailer.invite(email, body.name, "owner", None)
        return {"id": made, "emailed": sent}

    @routes.patch("/{workspace}", status_code=204)
    async def change(workspace: str, body: WorkspaceChange) -> None:
        cap = None if body.cap_usd is None else _cap(body.cap_usd)
        limits = (cap, body.requests_per_minute, body.concurrent_requests)
        if workspace == settings.workspace_id and any(x is not None for x in limits):
            # The settings are applied at every start and would undo the change.
            raise ApiError(409, "SET_BY_ENVIRONMENT", "Change this workspace's settings instead.")
        async with database():
            await access().change_workspace(workspace, body.status, *limits)

    every_route = APIRouter()
    every_route.include_router(routes)
    if wishes is not None:
        more = operator_preference_routes(operator, wishes)
        every_route.include_router(more)
    return every_route
