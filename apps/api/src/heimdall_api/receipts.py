"""The receipt: what was chosen, why, what it cost, and how it turned out."""

import json
from typing import Any

from .money import nanos_to_usd
from .signs import outcome_of


def _money(nanos: int | None) -> str | None:
    return None if nanos is None else nanos_to_usd(nanos)


def _attempt(row: Any) -> dict[str, Any]:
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
    }


def show_receipt(found: dict[str, Any]) -> dict[str, Any]:
    request = found["request"]
    attempts = [_attempt(a) for a in found["attempts"]]
    known = [a["cost_nanos"] for a in found["attempts"]]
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
        "decision": None if request["decision"] is None else json.loads(request["decision"]),
        "attempts": attempts,
        "currency": "USD",
        "cost": None if None in known else _money(sum(known)),
        "outcomes": found["outcomes"],
        **outcome_of(request["signs"], [(o["source"], o["result"]) for o in found["outcomes"]]),
        "signs": request["signs"],
    }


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
