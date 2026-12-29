"""Every model Heimdall can use live, made from the scorecard.

A model is left out unless the most a call could cost is known, because that much is held before
the call is made.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .gates import Needs, Rules, State, find_replaced, reasons
from .money import usd_to_nanos
from .pool import Model, PoolError, Prices
from .ranking import Ranker, Score, Task, load_tasks, read_scores

if TYPE_CHECKING:
    from .score_file import ScoreFile

SCORECARD = Path(__file__).parent / "scorecard.json"
GENERAL = Task("general", "Work of an unknown kind", frozenset(), frozenset())
EFFORTS = frozenset({"max", "xhigh", "high", "medium", "low", "minimal", "none"})
NEVER_CHARGED = frozenset({"web_search", "audio", "input_audio_cache"})
"""Prices of things that formats.py refuses to send."""
REMOVED_OUTPUTS = frozenset({"embedding", "embeddings", "rerank", "reranking"})
"""Embedders and rerankers are outside Heimdall's chat-routing objective."""
SPENDS_ON_ITS_OWN = ("perplexity/", "sakana/fugu-", "x-ai/grok-4.20-multi-agent")
"""These search the web or start other agents unasked, which a limit on the answer may not stop."""
IMAGE_CEILINGS = {
    "anthropic/": 4784,
    "google/gemini-3": 2240,
    "google/gemini-4": 2240,
    "google/gemini-helium": 2240,
    "openai/gpt-5.4": 12_000,
    "openai/gpt-5.5": 12_000,
    "openai/gpt-5.6": 36_000,
    "openai/gpt-6": 36_000,
}
"""The most tokens one image can cost, by the start of the model's id. Read on 2026-12-24 from
https://platform.claude.com/docs/en/build-with-claude/vision,
https://aistudio.google.com/docs/media-resolution and
https://developers.openai.com/api/docs/guides/images-vision (patches allowed times 1.2).
Other models have no published ceiling, so for them the whole context window is held."""
_MALFORMED = (KeyError, TypeError, ValueError, ArithmeticError, AttributeError)


class Unusable(Exception):
    """Why a model cannot be used live."""


@dataclass(frozen=True)
class Catalog:
    version: str
    cards: tuple[Mapping[str, Any], ...]
    """Only cards that also have an entry in `models`."""
    models: Mapping[str, Model]
    ranker: Ranker
    tasks: Mapping[str, Task]
    replaced: Mapping[str, str]
    known: frozenset[str] = frozenset()
    """Every model in the file, usable or not. All of them can be blocked."""
    shared: "tuple[ScoreFile, Sequence[Mapping[str, Any]]] | None" = None
    """The score file ranked with, and all the scorecard's cards, for models found later."""


def _nanos(usd: Any) -> int:
    return usd_to_nanos(str(usd), round_up=True)


def _per_million(usd: Any) -> int:
    return _nanos(Decimal(str(usd)) * 1_000_000)


def _dearest(entries: Sequence[Mapping[str, Any]], name: str) -> int | None:
    found = [_nanos(e[name]) for e in entries if e.get(name) is not None]
    return max(found, default=None)


def _tier(
    above: int, entries: Sequence[Mapping[str, Any]], write: int | None, image: int
) -> Prices:
    """One prompt length at its dearest hour. `cache_write` is the most a token read can cost."""
    read, answer = _dearest(entries, "input"), _dearest(entries, "output")
    if read is None or answer is None:
        raise Unusable("no_known_price")
    cached = _dearest(entries, "cache_read")
    # A write price below the input price is Google's storage fee, charged on top of the input.
    writing = read if write is None else write if write >= read else read + write
    hour = _dearest(entries, "cache_write_1h") or 0
    return Prices(
        above_tokens=above,
        input=read,
        output=answer,
        cache_read=read if cached is None else cached,
        # Model.worst_case already allows twice the input price for an hour-long write.
        cache_write=max(writing, cached or 0, image, hour if hour > 2 * read else 0),
    )


def _image_price(price: Mapping[str, Any]) -> int:
    """Check the prices of other things. Returns the most a token of an image can cost."""
    image_token = 0
    for name, usd in price["other_usd_per_unit"].items():
        million = _per_million(usd)
        if name == "image_token":
            image_token = million
        elif name == "image" and million <= _nanos(price["input"]):
            continue  # Priced by the token, like text. A dearer one is a price for each image.
        elif name == "internal_reasoning" and million <= _nanos(price["output"]):
            continue
        elif million and name not in NEVER_CHARGED:
            raise Unusable(f"cannot_bound_{name}")
    return image_token


def make_prices(price: Mapping[str, Any]) -> tuple[Prices, ...]:
    """The dearest price at any hour, for each prompt length."""
    if price["input"] is None or price["output"] is None:
        raise Unusable("no_known_price")
    image = _image_price(price)
    usual = [price, *price["by_time"]]
    write = _dearest(usual, "cache_write")
    tiers = [_tier(0, usual, write, image)]
    for longer in sorted(price["long_prompt"], key=lambda p: int(p["above_tokens"])):
        # A card gives the shortest prompt that pays this price; Prices wants the one before.
        above = int(longer["above_tokens"]) - 1
        if above < 1:
            raise Unusable("odd_prompt_length")
        own = _dearest([longer], "cache_write")
        tiers.append(_tier(above, [longer], write if own is None else own, image))
    return tuple(tiers)


def _limit(value: Any, name: str) -> int:
    if type(value) is not int or value < 1:
        raise Unusable(f"{name}_unknown")
    return value


def make_model(card: Mapping[str, Any], today: date, image_tokens: int | None = None) -> Model:
    """Raises Unusable, with the reason, when this model must not be used live."""
    # Asks for nothing and forbids nothing, so only the gates that hold for every request remain.
    anything = Needs(output_tokens=0, reads=frozenset())
    for reason in reasons(card, anything, Rules(), State(today)):
        if reason.strength == "never":
            raise Unusable(reason.name)
    if card["model_id"].startswith(SPENDS_ON_ITS_OWN):
        raise Unusable("spends_on_its_own")
    prices = make_prices(card["price_usd_per_million"])
    reads = {"image", "file"} & set(card["modality"]["input"])
    others = card["price_usd_per_million"]["other_usd_per_unit"]
    if _per_million(others.get("audio", 0)) > prices[0].input:
        reads.discard("file")  # A file may be a recording, which would cost more than is held.
    if "file" in reads and card["provider"] == "anthropic":
        reads.add("document")
    able = card["supports"]
    return Model(
        id=card["model_id"],
        prices=prices,
        context_tokens=_limit(card["limits"]["context_window"], "context_window"),
        max_output_tokens=_limit(card["limits"]["max_output"], "answer_limit"),
        tools=able["tools"] is True,
        json_schema=able["structured_output"] is True,
        efforts=EFFORTS & set(able["effort_levels"]),
        reads=frozenset(reads),
        image_tokens=image_tokens,
    )


def image_ceiling(model: str) -> int | None:
    return next((most for start, most in IMAGE_CEILINGS.items() if model.startswith(start)), None)


def _removed_output(card: Mapping[str, Any]) -> bool:
    modality = card.get("modality")
    if not isinstance(modality, Mapping):
        return False
    outputs = modality.get("output")
    if not isinstance(outputs, list):
        return False
    return any(
        isinstance(item, str) and item.strip().lower() in REMOVED_OUTPUTS for item in outputs
    )


def read_cards(path: Path) -> list[Mapping[str, Any]]:
    """Every card with a name, usable or not."""
    try:
        cards = json.loads(path.read_text(encoding="utf-8"))["models"]
    except (OSError, *_MALFORMED) as exc:
        raise PoolError(f"cannot read the scorecard: {type(exc).__name__}") from exc
    if not isinstance(cards, list):
        raise PoolError("cannot read the scorecard: models must be a list")
    found: list[Mapping[str, Any]] = [
        c
        for c in cards
        if isinstance(c, dict) and isinstance(c.get("model_id"), str) and not _removed_output(c)
    ]
    ids = [c["model_id"] for c in found]
    if len(set(ids)) != len(ids) or any(i.startswith("auto") for i in ids):
        raise PoolError("model ids must be unique, and 'auto' is reserved")
    return found


def load_catalog(path: Path = SCORECARD) -> Catalog:
    """Raises PoolError when the file cannot be used."""
    today = datetime.now(UTC).date()
    cards: list[Mapping[str, Any]] = []
    models: dict[str, Model] = {}
    scores: list[Score] = []
    family: dict[str, str] = {}
    newest = date.min
    known: set[str] = set()
    for card in read_cards(path):
        name = card["model_id"]
        try:
            known.add(name)
            read_on = date.fromisoformat(card["read_on"])
            if card["released"] is not None:
                date.fromisoformat(card["released"])
            own, kin = read_scores([card]), f"{card['provider']}/{card['family']}"
        except _MALFORMED:
            continue
        # Models we cannot use still help to place the ones we can.
        scores += own
        family[name], newest = kin, max(newest, read_on)
        try:
            models[name] = make_model(card, today, image_ceiling(name))
        except (Unusable, *_MALFORMED):
            continue
        cards.append(card)
    if not models:
        raise PoolError("the scorecard has no model that can be used")
    return Catalog(
        version=f"scorecard-{newest.isoformat()}",
        cards=tuple(cards),
        models=models,
        ranker=Ranker(scores, family),
        tasks=load_tasks(),
        replaced=find_replaced(cards),
        known=frozenset(known),
    )
