"""The models Heimdall supports, a page at a time, so people can pick instead of typing names.

The list is public. It holds published facts only, and is the same for everyone.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Response

from .ranking import NOT_ABILITY

MOST_SHOWN = 100
Sort = Literal["newest", "cheapest", "name"]
Can = Literal["tools", "images", "files", "free"]


def is_estimated(card: Mapping[str, Any]) -> bool:
    """Whether no test of ability is behind its standing, only its family or a guess."""
    return all(s.get("area") in NOT_ABILITY for s in card.get("scores") or ())


def _show(card: Mapping[str, Any]) -> dict[str, Any]:
    if card.get("pending"):
        # Nothing about price, limits or abilities, so it cannot pass for free or usable.
        return {
            "id": card["model_id"],
            "name": card["name"],
            "maker": card["provider"],
            "released": None,
            "input_usd_per_million": None,
            "output_usd_per_million": None,
            "context_tokens": None,
            "can": [],
            "new": card.get("new", False),
            "estimated": False,
            "pending": True,
        }
    price = card["price_usd_per_million"]
    reads = card["modality"]["input"]
    can = {
        "tools": card["supports"]["tools"] is True,
        "images": "image" in reads,
        "files": "file" in reads,
        "free": not price["input"] and not price["output"],
    }
    return {
        "id": card["model_id"],
        "name": card["name"],
        "maker": card["provider"],
        "released": card["released"],
        "input_usd_per_million": price["input"],
        "output_usd_per_million": price["output"],
        "context_tokens": card["limits"]["context_window"],
        "can": [name for name, able in can.items() if able],
        "new": card.get("new", False),
        "estimated": is_estimated(card),
        "pending": False,
    }


def orders(cards: Sequence[Mapping[str, Any]]) -> dict[Sort, list[dict[str, Any]]]:
    by_name = sorted(map(_show, cards), key=lambda m: (m["name"].lower(), m["id"]))
    return {
        "name": by_name,
        "newest": sorted(by_name, key=lambda m: m["released"] or "", reverse=True),
        "cheapest": sorted(
            by_name,
            key=lambda m: (
                (True, 0)
                if m["pending"]
                else (False, m["input_usd_per_million"] + m["output_usd_per_million"])
            ),
        ),
    }


def matching(
    models: Sequence[dict[str, Any]], search: str, can: Sequence[Can] | None
) -> list[dict[str, Any]]:
    """Each word of `search` is in the name, and each of `can` is true."""
    words = search.lower().split()
    return [
        m
        for m in models
        if all(w in f"{m['name']} {m['id']}".lower() for w in words)
        and set(can or ()) <= set(m["can"])
    ]


def model_list_route(
    cards: Sequence[Mapping[str, Any]] | Callable[[], Sequence[Mapping[str, Any]]],
) -> APIRouter:
    """Give a function when the cards can change. It must then return a new sequence."""
    routes = APIRouter()
    read = cards if callable(cards) else lambda: cards
    sorted_from = read()
    kept = orders(sorted_from)

    @routes.get("/v1/catalog")
    async def page(
        response: Response,
        search: Annotated[str, Query(max_length=100)] = "",
        can: Annotated[list[Can] | None, Query(max_length=4)] = None,
        sort: Sort = "newest",
        offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
        limit: Annotated[int, Query(ge=1, le=MOST_SHOWN)] = 50,
    ) -> dict[str, Any]:
        """Each word of `search` must be in the name, and each of `can` must be true."""
        nonlocal sorted_from, kept
        if (now := read()) is not sorted_from:
            sorted_from, kept = now, orders(now)
        found = matching(kept[sort], search, can)
        end = offset + limit
        response.headers["Cache-Control"] = "public, max-age=300"
        return {
            "models": found[offset:end],
            "total": len(found),
            "next": end if end < len(found) else None,
        }

    return routes
