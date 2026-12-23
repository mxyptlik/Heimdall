"""Reasons to rule a model out. Each has a name and one of three strengths.

`never` is final. `not_now` and `rather_not` move a model to the back, so that while any model is
allowed there is always a choice. Something we do not know counts against a model, never for it.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

Strength = Literal["never", "not_now", "rather_not"]
MARGIN = 0.9
"""Token counts are guesses, so leave a tenth of the context window free."""
WORST_UPTIME = 90.0
_VERSION = re.compile(r"v?\d+(\.\d+)*[a-z]?|\d{4,8}")
_TRIAL = {"preview", "beta", "alpha", "exp", "experimental"}


@dataclass(frozen=True)
class Reason:
    name: str
    strength: Strength


@dataclass(frozen=True)
class Needs:
    """What one request asks of a model."""

    input_tokens: int = 0
    output_tokens: int = 1000
    reads: frozenset[str] = frozenset({"text"})
    tools: bool = False
    json_schema: bool = False


@dataclass(frozen=True)
class Rules:
    """What the customer allows. Empty means anything."""

    models: frozenset[str] = frozenset()
    providers: frozenset[str] = frozenset()
    blocked: frozenset[str] = frozenset()
    """Models or providers."""
    open_weights_only: bool = False
    left_to_spend_usd: float | None = None


@dataclass(frozen=True)
class State:
    """What is known at this moment about models in general."""

    today: date
    resting: frozenset[str] = frozenset()
    """Models that failed a moment ago."""
    replaced: Mapping[str, str] = field(default_factory=dict)


def line_of(model_id: str) -> str:
    """The name without its version: gpt-6.2-sol and gpt-6.1-sol are both openai/gpt-sol."""
    provider, _, name = model_id.split(":")[0].partition("/")
    words = [w for w in name.lower().split("-") if not _VERSION.fullmatch(w) and w not in _TRIAL]
    # Some names run the version on: qwen3-coder, qwen3.5-coder.
    return f"{provider}/{'-'.join(re.sub(r'(?<=[a-z]{2})\d+(\.\d+)*$', '', w) for w in words)}"


def find_replaced(cards: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Models with a newer release of the same line that is not a preview."""
    lines: dict[str, list[tuple[str, str]]] = {}
    for card in cards:
        if card["released"] and card["variant"] is None and not is_trial(card["model_id"]):
            lines.setdefault(line_of(card["model_id"]), []).append(
                (card["released"], card["model_id"])
            )
    return {
        old: max(found)[1]
        for found in lines.values()
        for when, old in found
        if when < max(found)[0]
    }


def is_trial(model_id: str) -> bool:
    return bool(_TRIAL & set(re.split(r"[-:/]", model_id.lower())))


def most_it_could_cost(card: Mapping[str, Any], needs: Needs) -> float | None:
    price = card["price_usd_per_million"]
    if price["input"] is None or price["output"] is None:
        return None
    dearest = [price, *[p for p in price["long_prompt"] if needs.input_tokens > p["above_tokens"]]]
    read = max(max(p["input"], p.get("cache_write") or 0) for p in dearest)
    return float(
        (needs.input_tokens * read + needs.output_tokens * max(p["output"] for p in dearest)) / 1e6
    )


def reasons(card: Mapping[str, Any], needs: Needs, rules: Rules, state: State) -> list[Reason]:
    """Everything that counts against this model for this request."""
    found: list[Reason] = []

    def add(bad: bool, name: str, strength: Strength = "never") -> None:
        if bad:
            found.append(Reason(name, strength))

    model, provider = card["model_id"], card["provider"]
    limits, able, modality = card["limits"], card["supports"], card["modality"]

    add(bool(rules.models) and model not in rules.models, "not_on_the_customers_list")
    add(bool(rules.providers) and provider not in rules.providers, "provider_not_allowed")
    add(model in rules.blocked or provider in rules.blocked, "blocked_by_the_customer")
    add(rules.open_weights_only and not card["open_weight"], "not_open_weights")

    add(modality["output"] != ["text"], "does_not_answer_in_text")
    add(card["is_router"] or model == "openrouter/free", "chooses_a_model_itself")
    add(card["variant"] == "batch", "answers_hours_later")
    add(card["retires"] is not None and card["retires"] <= state.today.isoformat(), "retired")
    for kind in sorted(needs.reads - set(modality["input"])):
        add(True, f"cannot_read_{kind}")
    for wanted, ability in ((needs.tools, "tools"), (needs.json_schema, "structured_output")):
        add(wanted and able[ability] is False, f"no_{ability}")
        add(wanted and able[ability] is None, f"{ability}_unknown", "rather_not")

    window, longest = limits["context_window"], limits["max_output"]
    total = needs.input_tokens + needs.output_tokens
    add(window is not None and total > window * MARGIN, "too_long_for_it")
    add(window is None, "context_window_unknown", "rather_not")
    add(longest is not None and needs.output_tokens > longest, "answer_too_long_for_it")
    add(longest is None, "answer_limit_unknown", "rather_not")

    cost = most_it_could_cost(card, needs)
    # Without a price the spending limit could not be kept.
    add(cost is None, "no_known_price")
    left = rules.left_to_spend_usd
    add(cost is not None and left is not None and cost > left, "over_the_spending_limit")

    known = [h["uptime_1d"] for h in card["hosts"] or [] if h["uptime_1d"] is not None]
    add(model in state.resting, "failed_a_moment_ago", "not_now")
    add(bool(known) and max(known) < WORST_UPTIME, "unreliable_today", "not_now")
    add(not known, "health_unknown", "rather_not")
    add(model in state.replaced, "newer_version_exists", "rather_not")
    add(is_trial(model), "preview_release", "rather_not")
    add(card["variant"] == "free", "free_tier_limits", "rather_not")
    return found


def how_far_back(found: Sequence[Reason]) -> int | None:
    """0 for no objection, 1 for rather not, 2 for not now, None for never."""
    strengths = {r.strength for r in found}
    if "never" in strengths:
        return None
    return 2 if "not_now" in strengths else 1 if "rather_not" in strengths else 0
