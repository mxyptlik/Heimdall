"""The receipt: what was chosen, why, what it cost, and how it turned out."""

import json
from typing import Any

from .money import nanos_to_usd
from .signs import outcome_of


def _money(nanos: int | None) -> str | None:
    return None if nanos is None else nanos_to_usd(nanos)


def _field(row: Any, name: str, default: Any = None) -> Any:
    try:
        return row[name]
    except (KeyError, IndexError, TypeError):
        return default


_REASONS: dict[str, str] = {
    # The names choosing.py uses.
    "named_connection": "Chose this connection because you named it.",
    "same_conversation": "Kept this connection because the conversation is already using it.",
    "plan_renews_soonest": (
        "Chose this connection because its plan has allowance left and renews soonest."
    ),
    "back_to_plan": "Chose your plan again for this conversation, as it can serve it once more.",
    "cheapest_paid_by_use": (
        "Chose this connection because it is the cheapest paid-by-use one for this request."
    ),
    # Earlier and provider-recorded names that mean the same things.
    "sticky": "Kept this connection because the conversation is already using it.",
    "conversation": "Kept this connection because the conversation is already using it.",
    "plan": "Chose this connection because its plan has allowance left.",
    "plan_allowance": "Chose this connection because its plan has allowance left.",
    "cheapest": "Chose this connection because it is the cheapest one that can serve this model.",
    "cheapest_paid": "Chose this connection because it is the cheapest paid one for this model.",
    "named": "Chose this connection because you named it.",
    "named_by_user": "Chose this connection because you named it.",
    "ordered": "Chose this connection because it is first in your saved order.",
    "backup": "The first connection could not serve this request, so this backup was tried.",
    "fallback": "The first connection could not serve this request, so this backup was tried.",
    "plan_exhausted": "The plan ran out, so a paid connection was tried.",
    "plan_ran_out": "The plan ran out, so a paid connection was tried.",
}
_PLAN_RAN_OUT = "A plan ran out, so a paid connection was tried."
# A plan may refuse for other causes (an outage, say), and the refusal is not stored.
_PAID_TRIED = "The first connection could not serve this request, so a paid one was tried."
_BACKUP_TRIED = "The first connection could not serve this request, so this backup was tried."
_PLAN_REASONS = frozenset({"plan_exhausted", "plan_ran_out"})
_BACKUP_REASONS = frozenset({"backup", "fallback"})


def explain_connection(
    reason: str | None,
    paid_by: str | None,
    fallback: bool,
    *,
    present: bool = False,
    ran_out: bool = False,
) -> tuple[str | None, str | None]:
    """Plain-English reasons for a connection's selection and any fallback.

    Unknown reason strings are shown as given rather than dropped or refused.
    """
    why: str | None = None
    if reason is not None:
        why = _REASONS.get(reason, f"Chose this connection for this reason: {reason}.")
    if why is None and paid_by == "plan":
        why = "Chose this connection because it is paid by a plan."
    elif why is None and paid_by == "use":
        why = "Chose this connection because it is paid by use."
    elif why is None and present:
        why = "Chose this connection to serve this request."
    fallback_why: str | None = None
    if fallback:
        if reason in _PLAN_REASONS or (ran_out and paid_by == "use"):
            fallback_why = _PLAN_RAN_OUT
        elif reason not in _BACKUP_REASONS and paid_by == "use":
            fallback_why = _PAID_TRIED
        else:
            fallback_why = _BACKUP_TRIED
    return why, fallback_why


_explain_connection = explain_connection


def _attempt(row: Any, ran_out: bool = False) -> dict[str, Any]:
    connection_id = _field(row, "connection_id")
    provider = _field(row, "connection_provider")
    reason = _field(row, "connection_reason")
    paid_by = _field(row, "connection_paid_by")
    fallback = bool(_field(row, "connection_fallback", False))
    known = any(value is not None for value in (connection_id, provider, reason, paid_by))
    connection = (
        {
            "id": None if connection_id is None else str(connection_id),
            "provider": provider,
            "reason": reason,
            "paid_by": paid_by,
            "fallback": fallback,
        }
        if known or fallback
        else None
    )
    why, fallback_why = explain_connection(
        reason, paid_by, fallback, present=connection is not None, ran_out=ran_out
    )
    return {
        "model": row["model"],
        "served_model": row["served_model"],
        "state": row["state"],
        "held": _money(row["held_nanos"]),
        # Null until the real cost is known. The full hold is counted meanwhile.
        "cost": _money(row["cost_nanos"]),
        "cost_source": row["cost_source"],
        "input_tokens": row["input_tokens"],
        "output_tokens": row["output_tokens"],
        "cache_read_tokens": row["cache_read_tokens"],
        "cache_write_tokens": row["cache_write_tokens"],
        # Null for calls recorded before connections were attributed.
        "connection": connection,
        "connection_id": None if connection_id is None else str(connection_id),
        "connection_provider": provider,
        "connection_reason": reason,
        "connection_paid_by": paid_by,
        "connection_fallback": fallback,
        "why": why,
        "explanation": why,
        "connection_explanation": why,
        "fallback_why": fallback_why,
        "fallback_explanation": fallback_why,
        "connection_fallback_explanation": fallback_why,
    }


def show_receipt(found: dict[str, Any]) -> dict[str, Any]:
    request = found["request"]
    decision = None if request["decision"] is None else json.loads(request["decision"])
    ran_out = bool((decision or {}).get("plan_ran_out"))
    # A move from one paid connection to another is not the plan running out.
    paid_before = [None, *(_field(a, "connection_paid_by") for a in found["attempts"])]
    attempts = [
        _attempt(a, ran_out and before != "use")
        for a, before in zip(found["attempts"], paid_before, strict=False)
    ]
    known = [_field(a, "cost_nanos") for a in found["attempts"]]
    finished = request["finished_at"]
    return {
        "request_id": str(request["id"]),
        "requested_model": request["requested_model"],
        "api": request["api"],
        "state": request["state"],
        "task_id": None if request["task_id"] is None else str(request["task_id"]),
        "error": request["error_code"],
        "created_at": request["created_at"].isoformat(),
        "finished_at": None if finished is None else finished.isoformat(),
        "decision": decision,
        "attempts": attempts,
        "currency": "USD",
        "cost": None if None in known else _money(sum(known)),
        "outcomes": found["outcomes"],
        **outcome_of(request["signs"], [(o["source"], o["result"]) for o in found["outcomes"]]),
        "signs": request["signs"],
        **_judged(found.get("judge")),
    }


def _judged(found: Any) -> dict[str, Any]:
    """Only for a request whose text was sent to the judge."""
    if found is None:
        return {}
    return {"judge": {"model": found["judge"], "host": found["host"], "text_sent": True}}


def show_tasks(found: dict[str, Any]) -> dict[str, Any]:
    """The log of a conversation, oldest first. It is empty when the caller named the model."""

    def one(task: Any) -> dict[str, Any]:
        def mine(rows: Any) -> list[Any]:
            return [r for r in rows if r["task_id"] == task["id"]]

        results = {r["result"]: r["n"] for r in mine(found["outcomes"])}
        return {
            "task_id": str(task["id"]),
            "number": task["number"],
            "kind": task["kind"],
            "started_as": task["started_as"],
            "sure": None if task["sure"] is None else round(task["sure"], 2),
            "messages": task["messages"],
            "started_at": task["started_at"].isoformat(),
            "last_used_at": task["last_used_at"].isoformat(),
            "models": [
                {"model": r["model"], "calls": r["calls"], "cost": _money(r["cost_nanos"])}
                for r in mine(found["models"])
            ],
            "outcomes": {name: results.get(name, 0) for name in ("success", "failure")},
            "signs": {r["name"]: r["n"] for r in mine(found["signs"])},
        }

    return {"tasks": [one(t) for t in found["tasks"]], "currency": "USD"}
