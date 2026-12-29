"""Build the maker -> family -> model leaf tree and expand parent selections to leaves.

Only leaf model ids are persisted in a workspace policy. Selecting a maker or family is
expanded on the server at save time to the leaves that exist then; later children are
therefore never allowed automatically.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends

from .access import Person
from .model_identity import canonical_model_id
from .model_list import is_estimated

type Card = Mapping[str, Any]
MOST_SELECTION_LEAVES = 200


class ModelTreeError(ValueError):
    """A parent name is unknown or ambiguous."""


def maker_of(card: Card) -> str:
    provider = card.get("provider")
    if isinstance(provider, str) and provider:
        return provider
    return str(card["model_id"]).split("/")[0]


def family_of(card: Card) -> str:
    family = card.get("family")
    return family if isinstance(family, str) and family else "other"


def tree_leaf(card: Card) -> dict[str, Any]:
    model_id = str(card["model_id"])
    return {
        "id": model_id,
        "model_id": model_id,
        "name": card.get("name") or model_id,
        "maker": maker_of(card),
        "family": family_of(card),
        "variant": card.get("variant"),
        # Only when true, and only for a card that says what its scores are.
        **({"new": True} if card.get("new") else {}),
        **({"estimated": True} if "scores" in card and is_estimated(card) else {}),
    }


def build_tree(cards: Iterable[Card]) -> dict[str, Any]:
    """Makers -> families -> model leaves; each parent carries its current ``leaf_ids``."""
    makers: dict[str, dict[str, list[Card]]] = {}
    for card in cards:
        makers.setdefault(maker_of(card), {}).setdefault(family_of(card), []).append(card)

    shown_makers: list[dict[str, Any]] = []
    all_leaves: list[str] = []
    for maker_id in sorted(makers):
        families: list[dict[str, Any]] = []
        maker_leaves: list[str] = []
        for family_id in sorted(makers[maker_id]):
            leaves = sorted(
                (tree_leaf(card) for card in makers[maker_id][family_id]),
                key=lambda leaf: leaf["model_id"],
            )
            leaf_ids = [leaf["id"] for leaf in leaves]
            maker_leaves.extend(leaf_ids)
            families.append(
                {
                    "id": family_id,
                    "name": family_id,
                    "maker": maker_id,
                    "leaf_ids": leaf_ids,
                    "models": leaves,
                }
            )
        maker_leaves.sort()
        all_leaves.extend(maker_leaves)
        shown_makers.append(
            {
                "id": maker_id,
                "name": maker_id,
                "leaf_ids": maker_leaves,
                "families": families,
            }
        )
    return {"makers": shown_makers, "leaf_ids": sorted(all_leaves), "warnings": []}


@dataclass(frozen=True)
class SelectionExpansion:
    """The leaf ids a selection means, and any parent warning."""

    leaves: frozenset[str]
    warnings: tuple[dict[str, str], ...] = ()


def _indexes(
    cards: Sequence[Card],
) -> tuple[set[str], dict[str, list[str]], dict[str, list[str]], dict[str, list[str]]]:
    leaves: set[str] = set()
    by_maker: dict[str, list[str]] = {}
    by_family: dict[str, list[str]] = {}
    by_family_path: dict[str, list[str]] = {}
    for card in cards:
        model_id = str(card["model_id"])
        maker, family = maker_of(card), family_of(card)
        leaves.add(model_id)
        by_maker.setdefault(maker, []).append(model_id)
        by_family.setdefault(family, []).append(model_id)
        by_family_path.setdefault(f"{maker}/{family}", []).append(model_id)
    return leaves, by_maker, by_family, by_family_path


def _family_matches(by_family_path: Mapping[str, list[str]], name: str) -> list[str]:
    if name in by_family_path:
        return sorted(by_family_path[name])
    matches = [leaves for path, leaves in by_family_path.items() if path.split("/", 1)[1] == name]
    return sorted(matches[0]) if len(matches) == 1 else []


def family_matches(cards: Sequence[Card], name: str) -> list[str]:
    """Leaves under ``maker/family`` or an unambiguous bare family name."""
    _, _, _, by_family_path = _indexes(cards)
    return _family_matches(by_family_path, name)


def expand_selection(
    cards: Sequence[Card],
    models: Sequence[str] = (),
    *,
    makers: Sequence[str] = (),
    families: Sequence[str] = (),
    limit: int | None = MOST_SELECTION_LEAVES,
) -> SelectionExpansion:
    """Expand maker/family selections to current leaf ids.

    Exact leaf ids (and their exact aliases) are kept as named. A maker id or a family
    name may also be given inside ``models`` as a convenience. A token that matches
    nothing stays in the result so the normal unknown-model check explains it.
    """
    leaves, by_maker, by_family, by_family_path = _indexes(cards)
    found: list[str] = []
    seen: set[str] = set()

    def add(names: Iterable[str]) -> None:
        for name in names:
            if name in seen:
                continue
            seen.add(name)
            found.append(name)
            if limit is not None and len(found) > limit:
                raise ModelTreeError(f"models can have at most {limit} entries.")

    for parent in dict.fromkeys(makers):
        if parent not in by_maker:
            raise ModelTreeError(f"There is no maker named {parent!r} in the catalog.")
        add(sorted(by_maker[parent]))

    for parent in dict.fromkeys(families):
        matches = _family_matches(by_family_path, parent)
        if not matches:
            raise ModelTreeError(f"There is no family named {parent!r} in the catalog.")
        add(matches)

    for given in models:
        resolved = canonical_model_id(given)
        if resolved in leaves:
            add([resolved])
        elif resolved in by_maker:
            add(sorted(by_maker[resolved]))
        elif resolved in by_family_path:
            add(sorted(by_family_path[resolved]))
        elif resolved in by_family:
            paths = [path for path in by_family_path if path.split("/", 1)[1] == resolved]
            if len(paths) == 1:
                add(sorted(by_family_path[paths[0]]))
            else:
                raise ModelTreeError(
                    f"The family {resolved!r} exists under more than one maker; use maker/family."
                )
        else:
            add([resolved])

    return SelectionExpansion(frozenset(found))


def parent_warnings(
    cards: Sequence[Card],
    selected: Iterable[str],
    *,
    pinned: str | None = None,
) -> list[dict[str, str]]:
    """Warn about saved leaves that vanished and parents only partly captured."""
    chosen = set(selected)
    if pinned:
        chosen.add(pinned)
    leaves, by_maker, _, by_family_path = _indexes(cards)
    warnings: list[dict[str, str]] = []
    stale = sorted(chosen - leaves)
    if stale:
        shown = ", ".join(stale[:5]) + (f" and {len(stale) - 5} more" if len(stale) > 5 else "")
        warnings.append(
            {
                "code": "STALE_PARENT",
                "parent": "",
                "message": f"Saved models are no longer in the catalog: {shown}.",
            }
        )

    def partial(label: str, current: list[str]) -> None:
        selected_here = sorted(set(current) & chosen)
        if not selected_here or set(selected_here) == set(current):
            return
        missing = sorted(set(current) - set(selected_here))
        shown = ", ".join(missing[:5]) + (
            f" and {len(missing) - 5} more" if len(missing) > 5 else ""
        )
        warnings.append(
            {
                "code": "UNCAPTURED_PARENT",
                "parent": label,
                "message": (
                    f"{label} has models not in this selection ({shown}); "
                    "they are not allowed automatically."
                ),
            }
        )

    for maker in sorted(by_maker):
        partial(maker, by_maker[maker])
    for path in sorted(by_family_path):
        partial(path, by_family_path[path])
    return warnings


def catalog_tree_route(
    me: Callable[..., Any], cards: Sequence[Card] | Callable[[], Sequence[Card]]
) -> APIRouter:
    """The signed-in catalog tree endpoint: makers -> families -> model leaves."""
    from .people import _private, database

    routes = APIRouter(dependencies=[Depends(_private)])
    Me = Annotated[Person, Depends(me)]
    built: tuple[Sequence[Card], dict[str, Any]] | None = None

    @routes.get("/v1/catalog/tree")
    async def tree(_: Me) -> dict[str, Any]:
        nonlocal built
        async with database():
            now = cards() if callable(cards) else cards
            if built is not None and built[0] is now:
                return built[1]
            found = build_tree(now)
            if isinstance(now, tuple):  # A list may change in place; a tuple cannot.
                built = now, found
            return found

    return routes
