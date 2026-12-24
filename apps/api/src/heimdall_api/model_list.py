"""The models Heimdall supports, a page at a time, so people can pick instead of typing names.

The list is public. It holds published facts only, and is the same for everyone.
"""

from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Response

MOST_SHOWN = 100
Sort = Literal["newest", "cheapest", "name"]
Can = Literal["tools", "images", "files", "free"]


def _show(card: Mapping[str, Any]) -> dict[str, Any]:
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
    }


def model_list_route(cards: Sequence[Mapping[str, Any]]) -> APIRouter:
    routes = APIRouter()
    by_name = sorted(map(_show, cards), key=lambda m: (m["name"].lower(), m["id"]))
    orders: dict[Sort, list[dict[str, Any]]] = {
        "name": by_name,
        "newest": sorted(by_name, key=lambda m: m["released"] or "", reverse=True),
        "cheapest": sorted(
            by_name, key=lambda m: m["input_usd_per_million"] + m["output_usd_per_million"]
        ),
    }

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
        words = search.lower().split()
        found = [
            m
            for m in orders[sort]
            if all(w in f"{m['name']} {m['id']}".lower() for w in words)
            and set(can or ()) <= set(m["can"])
        ]
        end = offset + limit
        response.headers["Cache-Control"] = "public, max-age=300"
        return {
            "models": found[offset:end],
            "total": len(found),
            "next": end if end < len(found) else None,
        }

    return routes
