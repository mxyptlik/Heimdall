"""Offer-backed model choices for the router.

This module is the pure adapter between stored provider :class:`~heimdall_api.offer.Offer` records,
the scorecard cards and the existing router shapes:

* :func:`build_offer_catalog` calls :func:`~heimdall_api.offer_matching.group_offers` unchanged.
  Only an exact, provable identity match attaches an offer to a card. Unmatched offers stay in
  :attr:`OfferCatalog.unmatched`, never merged into another card or into each other across
  connections.
* :class:`ModelOffers` exposes one matched model card with every offer that names it.
  :class:`OfferFacts` exposes each offer's own limits, doors/formats, prices, privacy, paid-by
  and allowances. Facts are never copied from another offer for the same model.
* :func:`select_offer` chooses one matched offer for a request with
  :func:`~heimdall_api.choosing.diagnose_connections`, so connection eligibility, privacy,
  ordering and failover stay in ``choosing.py``. It refuses to fall back to unmatched offers.
* :func:`price_for_offer` and :func:`cost_for_offer` delegate to
  :func:`~heimdall_api.choosing.price_for_request` and keep exact ``Decimal`` money.
  :func:`nanos_for_offer` and :func:`cost_nanos_for_offer` delegate to
  :func:`~heimdall_api.costs.price_from_offer` for ledger units. Unknown prices stay ``None``.
* :func:`offer_backed_catalog` builds a per-request :class:`~heimdall_api.catalog.Catalog` view
  with only matched, eligible offers' models. :meth:`~heimdall_api.live.LiveRouter.with_offers`
  uses it; when no offers are supplied, or no connections exist, the existing scorecard-only
  router is returned unchanged.

The request path is responsible for assembling the workspace's connections, the present offers
from :class:`~heimdall_api.offer_store.OfferStore` for those connections, and a
:class:`~heimdall_api.choosing.RequestFacts` from the request. Nothing in this module reads the
database, network, clock or randomness.
"""

import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal

from .catalog import Catalog, Unusable, image_ceiling, make_model
from .choosing import (
    ChoiceDiagnosis,
    ChoiceReason,
    ConnectionChoice,
    PlanState,
    RequestFacts,
    TokenPrice,
    diagnose_connections,
    effective_output_tokens,
    price_for_request,
)
from .connections import Connection, PaidBy
from .costs import TokenPrice as NanosTokenPrice
from .costs import price_from_offer as standard_price_from_offer
from .errors import ApiError
from .gates import find_replaced
from .money import token_cost_ceiling
from .offer import Allowance, Door, Limits, Offer, Price, Privacy
from .offer_card import as_card
from .offer_matching import OfferGroup, group_offers
from .pool import Model

type Card = Mapping[str, Any]

NOT_CHAT_KINDS = frozenset({"decision", "image", "video", "speech", "transcription", "realtime"})
"""Offer kinds that cannot answer a chat request. ``other`` means the source could not say,
so it stays usable. Embedding and reranking models never become offers: the sources skip them."""

__all__ = [
    "ModelOffers",
    "OfferCatalog",
    "OfferFacts",
    "OfferSelection",
    "best_cost",
    "best_price",
    "build_offer_catalog",
    "choose_offer",
    "cost_for_offer",
    "cost_nanos_for_offer",
    "diagnose_offer",
    "model_for_offer",
    "nanos_for_offer",
    "offer_backed_catalog",
    "offer_problem",
    "price_for_model_offer",
    "price_for_offer",
    "select_offer",
]


@dataclass(frozen=True)
class OfferFacts:
    """One matched offer's own facts under its card.

    ``offer`` is the whole stored offer. Every property reads that same offer; nothing is
    filled in from another offer or from the scorecard. ``None`` means unknown, never zero.
    """

    offer: Offer
    card: Card

    @property
    def model_id(self) -> str:
        value = self.card.get("model_id")
        return value if isinstance(value, str) and value else self.offer.id

    @property
    def connection(self) -> str:
        return self.offer.connection

    @property
    def provider(self) -> str:
        """The provider id this offer is sold through (the offer's connection)."""
        return self.offer.connection

    @property
    def offer_id(self) -> str:
        return self.offer.id

    @property
    def limits(self) -> Limits:
        return self.offer.limits

    @property
    def doors(self) -> tuple[Door, ...]:
        return self.offer.doors

    @property
    def formats(self) -> tuple[str, ...]:
        """Every request format the offer has a door for, sorted and without repeats."""
        return tuple(sorted({door.format for door in self.offer.doors}))

    @property
    def base_urls(self) -> tuple[str, ...]:
        """Every base URL named by the offer's doors, sorted and without repeats."""
        return tuple(sorted({door.base_url for door in self.offer.doors}))

    @property
    def prices(self) -> tuple[Price, ...]:
        return self.offer.prices

    @property
    def privacy(self) -> Privacy:
        return self.offer.privacy

    @property
    def paid_by(self) -> Literal["use", "plan"] | None:
        return self.offer.paid_by

    @property
    def allowances(self) -> tuple[Allowance, ...]:
        return self.offer.allowances

    def as_card(self) -> dict[str, Any]:
        """This offer in the scorecard shape, keeping identity and scores from ``card``."""
        return as_card(self.offer, self.card)

    def as_model(self, *, today: date | None = None) -> Model:
        """This offer's router model, or raise :class:`~heimdall_api.catalog.Unusable`.

        Unknown limits or prices make it unusable rather than guessed.
        """
        day = today if today is not None else datetime.now(UTC).date()
        return model_for_offer(self.offer, self.card, model_id=self.model_id, today=day)


def model_for_offer(
    offer: Offer,
    card: Card | None = None,
    *,
    model_id: str | None = None,
    today: date | None = None,
) -> Model:
    """One offer's router model built only from that offer's card facts.

    Limits, abilities and prices come from ``offer``; ``card`` supplies identity and scores.
    Raises :class:`~heimdall_api.catalog.Unusable` when the offer's kind is not a chat model,
    or when limits or prices are unknown or cannot be bounded.
    """
    if offer.kind in NOT_CHAT_KINDS:
        raise Unusable(f"{offer.kind}_is_not_a_chat_model")
    source: dict[str, Any] = dict(card) if card is not None else {}
    target: Any = model_id if model_id is not None else source.get("model_id", offer.id)
    if not isinstance(target, str) or not target:
        target = offer.id
    source["model_id"] = target
    day = today if today is not None else datetime.now(UTC).date()
    return make_model(as_card(offer, source), day, image_ceiling(target))


def offer_problem(
    offer: Offer,
    card: Card | None = None,
    *,
    model_id: str | None = None,
    today: date | None = None,
) -> str | None:
    """Why one offer cannot be built into a model, or None when it is usable.

    Uses the same :func:`model_for_offer` check as serving, so unknown or unbounded
    prices and limits fail closed.
    """
    try:
        model_for_offer(offer, card, model_id=model_id, today=today)
    except Unusable as exc:
        return f"{offer.connection}/{offer.id}: {exc}"
    except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError) as exc:
        return f"{offer.connection}/{offer.id}: {type(exc).__name__}"
    return None


@dataclass(frozen=True)
class ModelOffers:
    """One matched scorecard card and every offer that provably names it.

    ``offers`` keeps ``group_offers`` order: by ``connection``, ``id``, ``read_at`` and input
    position. Each offer stays whole and individual.
    """

    model_id: str
    card: Card
    offers: tuple[Offer, ...]

    @property
    def facts(self) -> tuple[OfferFacts, ...]:
        return tuple(OfferFacts(offer, self.card) for offer in self.offers)

    @property
    def connections(self) -> tuple[str, ...]:
        return tuple(sorted({offer.connection for offer in self.offers}))

    def on_connection(self, connection: str) -> tuple[Offer, ...]:
        return tuple(offer for offer in self.offers if offer.connection == connection)

    def facts_on(self, connection: str) -> tuple[OfferFacts, ...]:
        return tuple(facts for facts in self.facts if facts.connection == connection)

    def has_offer(self, offer: Offer) -> bool:
        return any(known == offer for known in self.offers)

    def facts_for(self, offer: Offer) -> OfferFacts:
        """The facts of one of this model's matched offers, or raise ``ValueError``."""
        if not self.has_offer(offer):
            raise ValueError(
                f"offer {offer.connection!r}/{offer.id!r} is not a matched offer of"
                f" {self.model_id!r}"
            )
        return OfferFacts(offer, self.card)

    def as_card(self, offer: Offer) -> dict[str, Any]:
        return self.facts_for(offer).as_card()

    def as_model(self, offer: Offer, *, today: date | None = None) -> Model:
        return self.facts_for(offer).as_model(today=today)


class Built:
    """What has been worked out from one catalog's offers, so that it is done only once.

    It belongs to that `OfferCatalog` (and the copies `replace` makes of it) and goes with it, so
    nothing here outlives a change of its offers or reaches another workspace's catalog.
    """

    def __init__(self) -> None:
        self.models: dict[tuple[str, int, date], tuple[Offer, Card, dict[str, Any], Model] | None]
        self.models = {}
        """By model, offer and date: the offer's card and model, or None when it has none."""
        self.views: dict[Any, Any] = {}
        """Router views over the offers last chosen; see `LiveRouter.with_offers`."""


@dataclass(frozen=True)
class OfferCatalog:
    """Matched models by card model id, and unmatched offer groups kept apart.

    ``models`` is ordered by model id and contains only offers found usable for selection.
    ``unmatched`` contains the card-less groups returned by
    :func:`~heimdall_api.offer_matching.group_offers`. ``matched`` keeps every matched offer
    before usability filtering, and ``problems`` records per-model usability explanations, so
    diagnostics can still explain why a model was left out. ``stored`` says whether any stored
    offer was present before policy or usability filtering, distinguishing an empty store from
    one whose offers were all filtered.
    """

    models: Mapping[str, ModelOffers]
    unmatched: tuple[OfferGroup, ...]
    matched: Mapping[str, ModelOffers] = field(default_factory=dict)
    problems: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    stored: bool = False
    busy: Mapping[str, ApiError] = field(default_factory=dict)
    """Models left out only by a rate limit, with the answer to give if one is asked for."""
    built: Built = field(default_factory=Built, compare=False, repr=False)

    @property
    def model_ids(self) -> tuple[str, ...]:
        return tuple(self.models)

    @property
    def is_empty(self) -> bool:
        return not self.models and not self.unmatched and not self.matched and not self.stored

    @property
    def has_offers(self) -> bool:
        return not self.is_empty

    @property
    def unmatched_offers(self) -> tuple[Offer, ...]:
        return tuple(offer for group in self.unmatched for offer in group.offers)

    def get(self, model_id: str) -> ModelOffers | None:
        return self.models.get(model_id)

    def offers_for(self, model_id: str, connection: str | None = None) -> tuple[Offer, ...]:
        """Matched offers for a model, optionally only those on one connection."""
        group = self.models.get(model_id)
        if group is None:
            return ()
        return group.offers if connection is None else group.on_connection(connection)

    def facts_for(self, model_id: str, connection: str | None = None) -> tuple[OfferFacts, ...]:
        """Per-offer facts for a model, optionally only those on one connection."""
        group = self.models.get(model_id)
        if group is None:
            return ()
        return group.facts if connection is None else group.facts_on(connection)

    def connections_for(self, model_id: str) -> tuple[str, ...]:
        group = self.models.get(model_id)
        return () if group is None else group.connections

    def unmatched_on(self, connection: str) -> tuple[Offer, ...]:
        return tuple(
            offer
            for group in self.unmatched
            for offer in group.offers
            if offer.connection == connection
        )

    def diagnose(
        self,
        model_id: str,
        request: RequestFacts,
        connections: Sequence[Connection],
        plans: Mapping[uuid.UUID, PlanState] | None = None,
    ) -> ChoiceDiagnosis:
        return diagnose_offer(self, model_id, request, connections, plans)

    def select(
        self,
        model_id: str,
        request: RequestFacts,
        connections: Sequence[Connection],
        plans: Mapping[uuid.UUID, PlanState] | None = None,
    ) -> "OfferSelection | None":
        return select_offer(self, model_id, request, connections, plans)

    def backed_catalog(
        self,
        base: Catalog,
        *,
        request: RequestFacts,
        connections: Sequence[Connection],
        plans: Mapping[uuid.UUID, PlanState] | None = None,
        today: date | None = None,
    ) -> Catalog:
        return offer_backed_catalog(
            base,
            self,
            request=request,
            connections=connections,
            plans=plans,
            today=today,
        )


def build_offer_catalog(offers: Iterable[Offer], cards: Iterable[Card]) -> OfferCatalog:
    """Group stored offers onto scorecard cards using :func:`group_offers` strictly.

    A group without a card stays in ``unmatched``; it never creates a model entry.
    """
    stored = list(offers)
    grouped = group_offers(stored, list(cards))
    models: dict[str, ModelOffers] = {}
    unmatched: list[OfferGroup] = []
    for group in grouped:
        if group.card is None or group.model_id is None:
            unmatched.append(group)
            continue
        models[group.model_id] = ModelOffers(group.model_id, group.card, group.offers)
    return OfferCatalog(
        models=models,
        unmatched=tuple(unmatched),
        matched=dict(models),
        stored=bool(stored),
    )


def price_for_offer(
    offer: Offer,
    input_tokens: int,
    output_tokens: int,
    now: datetime,
) -> TokenPrice | None:
    """The request price in exact USD Decimals for one offer, or None when unknown.

    Uses :func:`heimdall_api.choosing.price_for_request`: only per-million input/output lines
    apply, long-prompt lines are strict ``above_tokens``, hourly lines follow ``now``, and
    conditional lines are ignored. Missing input or output price returns None.
    """
    return price_for_request(offer, input_tokens, output_tokens, now)


def cost_for_offer(
    offer: Offer,
    input_tokens: int,
    output_tokens: int,
    now: datetime,
) -> Decimal | None:
    """The exact request cost in USD for one offer, or None when its price is unknown."""
    price = price_for_offer(offer, input_tokens, output_tokens, now)
    return None if price is None else price.cost_usd


def nanos_for_offer(offer: Offer, input_tokens: int) -> NanosTokenPrice | None:
    """The standard on-demand prices of one offer in nanos per million tokens, or None.

    Uses :func:`heimdall_api.costs.price_from_offer`: tiers, batch, regions, details, hourly
    lines and non-standard cache lifetimes are ignored. Missing input or output price returns
    None; missing cache prices fall back to input in ``costs.py``.
    """
    return standard_price_from_offer(offer, input_tokens)


def cost_nanos_for_offer(
    offer: Offer,
    input_tokens: int,
    output_tokens: int,
) -> int | None:
    """Exact standard on-demand cost in nano-dollars, rounded up, or None when unknown."""
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("token counts must not be negative")
    price = nanos_for_offer(offer, input_tokens)
    if price is None:
        return None
    return token_cost_ceiling(input_tokens, price.input) + token_cost_ceiling(
        output_tokens, price.output
    )


def _diagnose(
    group: ModelOffers,
    request: RequestFacts,
    connections: Sequence[Connection],
    plans: Mapping[uuid.UUID, PlanState] | None,
) -> ChoiceDiagnosis:
    """Diagnose one matched group, bridging provider-specific offer ids for ``choosing``.

    ``choosing.diagnose_connections`` requires every offer in its sequence to share one
    ``Offer.id``. Offers matched to the same card legitimately use different provider names
    (for example ``anthropic/claude-haiku-5.5`` and ``claude-haiku-5.5``), so each is presented
    to ``choosing`` under the card's model id and a chosen copy is mapped back to the stored
    offer. No fact of the chosen offer is changed or borrowed from another offer.
    """
    originals: dict[int, Offer] = {}
    presented: list[Offer] = []
    for offer in group.offers:
        shown = (
            offer if offer.id == group.model_id else offer.model_copy(update={"id": group.model_id})
        )
        originals[id(shown)] = offer
        presented.append(shown)
    diagnosis = diagnose_connections(request, connections, presented, plans)
    choice = diagnosis.choice
    if choice is None:
        return diagnosis
    original = originals.get(id(choice.offer), choice.offer)
    if original is choice.offer:
        return diagnosis
    return ChoiceDiagnosis(replace(choice, offer=original), diagnosis.excluded)


def diagnose_offer(
    catalog: OfferCatalog,
    model_id: str,
    request: RequestFacts,
    connections: Sequence[Connection],
    plans: Mapping[uuid.UUID, PlanState] | None = None,
) -> ChoiceDiagnosis:
    """Diagnose a connection choice for one matched model, or no choice if it is unmatched.

    The router asks this only about a model its own rules permit and that it cannot use, so a
    model that is only waiting out a rate limit raises its ``busy`` answer here.
    """
    if model_id in catalog.busy:
        raise catalog.busy[model_id]
    group = catalog.models.get(model_id)
    if group is None:
        group = catalog.matched.get(model_id)
    if group is None:
        return ChoiceDiagnosis(None, ())
    return _diagnose(group, request, connections, plans)


def select_offer(
    catalog: OfferCatalog,
    model_id: str,
    request: RequestFacts,
    connections: Sequence[Connection],
    plans: Mapping[uuid.UUID, PlanState] | None = None,
    *,
    today: date | None = None,
) -> "OfferSelection | None":
    """Choose the best eligible matched offer for this model and request, or None.

    Only offers in the model's matched group are passed to ``choosing.diagnose_connections``.
    An unknown model, a model with only unmatched offers, or a request no connection can serve
    returns None. A selected offer whose own limits or prices cannot be bounded is skipped and
    the next eligible offer is tried, so one unusable offer never hides a serviceable one.
    """
    group = catalog.models.get(model_id)
    if group is None:
        return None
    day = today if today is not None else request.now.astimezone(UTC).date()
    found = _usable_choice(catalog.built, group, request, connections, plans, day)
    if found is None:
        return None
    choice = found[0]
    price = price_for_offer(
        choice.offer,
        request.input_tokens,
        effective_output_tokens(request, choice.offer),
        request.now,
    )
    standard = nanos_for_offer(choice.offer, request.input_tokens)
    return OfferSelection(group, choice, price, standard)


def _built_model(
    built: Built, group: ModelOffers, offer: Offer, day: date
) -> tuple[Offer, Card, dict[str, Any], Model] | None:
    """The offer's card and model under `group`, or None when it cannot be built.

    Neither depends on the request, so each is built once for a catalog.
    """
    key = (group.model_id, id(offer), day)
    if key in built.models:
        kept = built.models[key]
        if kept is None or (kept[0] is offer and kept[1] is group.card):
            return kept
    found = None
    if offer.kind not in NOT_CHAT_KINDS:
        try:
            card = as_card(offer, {**group.card, "model_id": group.model_id})
            model = make_model(card, day, image_ceiling(group.model_id))
            found = (offer, group.card, card, model)
        except (Unusable, KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
            pass
    built.models[key] = found
    return found


def _usable_choice(
    built: Built,
    group: ModelOffers,
    request: RequestFacts,
    connections: Sequence[Connection],
    plans: Mapping[uuid.UUID, PlanState] | None,
    day: date,
) -> tuple[ConnectionChoice, Offer, dict[str, Any], Model] | None:
    """The best eligible offer that can be built, with its card and model."""
    remaining = group.offers
    while remaining:
        candidate_group = ModelOffers(group.model_id, group.card, remaining)
        choice = _diagnose(candidate_group, request, connections, plans).choice
        if choice is None:
            return None
        found = _built_model(built, group, choice.offer, day)
        if found is None:
            remaining = tuple(item for item in remaining if item is not choice.offer)
            continue
        return choice, choice.offer, found[2], found[3]
    return None


choose_offer = select_offer


@dataclass(frozen=True)
class OfferSelection:
    """The chosen matched offer and its exact prices for one request."""

    model: ModelOffers
    choice: ConnectionChoice
    price: TokenPrice | None
    standard: NanosTokenPrice | None
    """Standard on-demand prices in nanos per million tokens, or None when unknown."""

    @property
    def model_id(self) -> str:
        return self.model.model_id

    @property
    def offer(self) -> Offer:
        return self.choice.offer

    @property
    def facts(self) -> OfferFacts:
        return self.model.facts_for(self.choice.offer)

    @property
    def connection(self) -> str:
        return self.choice.offer.connection

    @property
    def connection_id(self) -> uuid.UUID:
        return self.choice.connection_id

    @property
    def provider_id(self) -> str:
        return self.choice.provider_id

    @property
    def base_url(self) -> str:
        return self.choice.base_url

    @property
    def reason(self) -> ChoiceReason:
        return self.choice.reason

    @property
    def paid_by(self) -> PaidBy:
        return self.choice.paid_by

    @property
    def why(self) -> str:
        return self.choice.why

    @property
    def cost_usd(self) -> Decimal | None:
        return None if self.price is None else self.price.cost_usd


def price_for_model_offer(
    catalog: OfferCatalog,
    model_id: str,
    offer: Offer,
    input_tokens: int,
    output_tokens: int,
    now: datetime,
) -> TokenPrice | None:
    """Price one offer only when it is a matched offer of ``model_id``.

    Raises ``ValueError`` for an unknown model, an unmatched offer or an offer matched to a
    different model, so an offer can never be priced under the wrong card.
    """
    group = catalog.models.get(model_id)
    if group is None or not group.has_offer(offer):
        raise ValueError(
            f"offer {offer.connection!r}/{offer.id!r} is not a matched offer of {model_id!r}"
        )
    return price_for_offer(offer, input_tokens, output_tokens, now)


def best_price(
    catalog: OfferCatalog,
    model_id: str,
    request: RequestFacts,
    connections: Sequence[Connection],
    plans: Mapping[uuid.UUID, PlanState] | None = None,
) -> TokenPrice | None:
    """The price of the best eligible matched offer for a model, or None when unknown."""
    selection = select_offer(catalog, model_id, request, connections, plans)
    return None if selection is None else selection.price


def best_cost(
    catalog: OfferCatalog,
    model_id: str,
    request: RequestFacts,
    connections: Sequence[Connection],
    plans: Mapping[uuid.UUID, PlanState] | None = None,
) -> Decimal | None:
    """The exact USD cost through the best eligible matched offer, or None."""
    price = best_price(catalog, model_id, request, connections, plans)
    return None if price is None else price.cost_usd


KEPT_VIEWS = 4


def kept_view[T](
    base: Catalog,
    offers: OfferCatalog,
    *,
    request: RequestFacts,
    connections: Sequence[Connection],
    plans: Mapping[uuid.UUID, PlanState] | None,
    today: date,
    make: Callable[[Catalog], T],
) -> T:
    """`make(offer_backed_catalog(...))`, made again only when other offers are chosen.

    Which offer serves each model is worked out for every request.
    """
    chosen = _chosen(offers, request, connections, plans, today)
    key = (id(base), today, tuple((model_id, id(offer)) for model_id, offer, _, _ in chosen))
    views = offers.built.views
    kept = views.get(key)
    if kept is not None and kept[0] is base:
        found: T = kept[1]
        return found
    made = make(_catalog_of(base, chosen))
    if len(views) >= KEPT_VIEWS:
        views.clear()
    views[key] = (base, made)
    return made


def offer_backed_catalog(
    base: Catalog,
    offers: OfferCatalog,
    *,
    request: RequestFacts,
    connections: Sequence[Connection],
    plans: Mapping[uuid.UUID, PlanState] | None = None,
    today: date | None = None,
) -> Catalog:
    """A per-request catalog using only offers matched to cards and eligible for this request.

    For each matched model id, :func:`select_offer` picks the best eligible offer on this
    workspace's connections, then :func:`offer_card.as_card` and :func:`catalog.make_model`
    build the model. A model with no matched offer, no eligible connection, unknown limits or
    unknown prices is left out: nothing is borrowed from the scorecard model or from an
    unmatched offer. Ranking, tasks and version come from ``base``; cards and replaced-model
    links are rebuilt from the chosen offers' cards.

    Returns a Catalog with no models when offers exist but none can serve. A caller that wants
    the scorecard-only fallback when there are no offers or connections should check those
    first (as :meth:`heimdall_api.live.LiveRouter.with_offers` does).
    """
    day = today if today is not None else request.now.astimezone(UTC).date()
    chosen = _chosen(offers, request, connections, plans, day)
    return _catalog_of(base, chosen)


type Chosen = list[tuple[str, Offer, dict[str, Any], Model]]


def _chosen(
    offers: OfferCatalog,
    request: RequestFacts,
    connections: Sequence[Connection],
    plans: Mapping[uuid.UUID, PlanState] | None,
    day: date,
) -> Chosen:
    """For each model that can serve this request, the offer it uses, with its card and model."""
    chosen: Chosen = []
    for model_id in sorted(offers.models):
        group = offers.models[model_id]
        found = _usable_choice(offers.built, group, request, connections, plans, day)
        if found is not None:
            chosen.append((model_id, found[1], found[2], found[3]))
    return chosen


def _catalog_of(base: Catalog, chosen: Chosen) -> Catalog:
    cards: list[Card] = [card for _, _, card, _ in chosen]
    models = {model_id: model for model_id, _, _, model in chosen}
    return Catalog(
        version=base.version,
        cards=tuple(cards),
        models=models,
        ranker=base.ranker,
        tasks=base.tasks,
        replaced=find_replaced(cards),
        known=base.known | frozenset(models),
    )
