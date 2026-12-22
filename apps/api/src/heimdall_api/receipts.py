"""The receipt: what was chosen, why, what it cost, and how it turned out."""

import json
from typing import Any

from .money import nanos_to_usd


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
        "error": request["error_code"],
        "created_at": request["created_at"].isoformat(),
        "finished_at": None if finished is None else finished.isoformat(),
        "decision": None if request["decision"] is None else json.loads(request["decision"]),
        "attempts": attempts,
        "currency": "USD",
        "cost": None if None in known else _money(sum(known)),
        "outcomes": found["outcomes"],
    }
