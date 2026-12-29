"""The models Heimdall may use, what they cost, and which tasks each is good enough for."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from .money import token_cost_ceiling, usd_to_nanos

DEFAULT_POOL = Path(__file__).parent / "pool.json"


class PoolError(Exception):
    pass


@dataclass(frozen=True)
class Prices:
    """Nanos per million tokens, for prompts longer than `above_tokens`."""

    above_tokens: int
    input: int
    output: int
    cache_read: int
    cache_write: int


@dataclass(frozen=True)
class Model:
    id: str
    prices: tuple[Prices, ...]
    """Cheapest prompt length first. The first entry applies to every prompt."""
    context_tokens: int
    max_output_tokens: int
    tools: bool
    json_schema: bool
    efforts: frozenset[str]
    reads: frozenset[str] = frozenset()
    """What it takes besides text: `image`, `file`, and `document` for files in Anthropic's form."""
    image_tokens: int | None = None
    """The most one image can cost, as published by its maker. None if not published."""

    def most_tokens(self, text_bytes: int, images: int, *, files: bool) -> int:
        """No request can use more input than this. A token is never shorter than a byte."""
        if files or (images and self.image_tokens is None):
            return self.context_tokens
        return min(text_bytes + images * (self.image_tokens or 0), self.context_tokens)

    def worst_case(self, input_tokens: int, output_tokens: int, *, hour_cache: bool) -> int:
        """The most a call can cost, given upper bounds on its tokens."""
        tokens = min(input_tokens, self.context_tokens)
        worst = 0
        for price in self.prices:
            if tokens > price.above_tokens or price.above_tokens == 0:
                rate = max(price.input, price.cache_write)
                if hour_cache:  # hour-long cache writes cost up to twice the input price
                    rate = max(rate, 2 * price.input)
                cost = token_cost_ceiling(tokens, rate)
                worst = max(worst, cost + token_cost_ceiling(output_tokens, price.output))
        return worst

    def price_at(self, input_tokens: int) -> Prices:
        """The price for a prompt this long."""
        return [p for p in self.prices if input_tokens > p.above_tokens or p.above_tokens == 0][-1]

    def expected(self, input_tokens: int, output_tokens: int, *, cached: bool) -> int:
        price = self.price_at(input_tokens)
        return token_cost_ceiling(
            input_tokens, price.cache_read if cached else price.input
        ) + token_cost_ceiling(output_tokens, price.output)


@dataclass(frozen=True)
class Choice:
    model: str
    effort: str | None


@dataclass(frozen=True)
class Pool:
    version: str
    basis: str
    models: Mapping[str, Model]
    safe_default: Choice
    high_risk: tuple[Choice, ...]
    tasks: Mapping[str, tuple[Choice, ...]]


def _prices(item: Mapping[str, Any], above: int) -> Prices:
    def price(name: str, fallback: str) -> int:
        key = f"{name}_usd_per_million"
        value = item.get(key, item[f"{fallback}_usd_per_million"])
        return usd_to_nanos(str(value), round_up=True)

    return Prices(
        above_tokens=above,
        input=price("input", "input"),
        output=price("output", "output"),
        cache_read=price("cache_read", "input"),
        cache_write=price("cache_write", "input"),
    )


def _model(item: Mapping[str, Any]) -> Model:
    longer = [_prices(p, int(p["above_tokens"])) for p in item.get("long_prompt_prices", [])]
    model = Model(
        id=str(item["id"]),
        prices=(_prices(item, 0), *sorted(longer, key=lambda p: p.above_tokens)),
        context_tokens=int(item["context_tokens"]),
        max_output_tokens=int(item["max_output_tokens"]),
        tools=item["tools"] is True,
        json_schema=item["json_schema"] is True,
        efforts=frozenset(str(e) for e in item["efforts"]),
        reads=frozenset(str(r) for r in item.get("reads", [])),
        image_tokens=None if item.get("image_tokens") is None else int(item["image_tokens"]),
    )
    if not model.reads <= {"image", "file", "document"}:
        raise PoolError(f"{model.id}: reads may list only image, file and document")
    if model.image_tokens is not None and model.image_tokens < 1:
        raise PoolError(f"{model.id}: image_tokens must be positive")
    if model.context_tokens < 1 or model.max_output_tokens < 1:
        raise PoolError(f"{model.id}: token limits must be positive")
    if any(p.above_tokens < 1 for p in longer):
        raise PoolError(f"{model.id}: long prompt prices need a positive length")
    return model


def load_pool(path: Path = DEFAULT_POOL) -> Pool:
    """Read the pool. A mistake in it stops start-up rather than loosening a rule."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
        listed = [_model(item) for item in raw["models"]]
        models = {m.id: m for m in listed}

        def choice(item: Mapping[str, Any]) -> Choice:
            found = Choice(str(item["model"]), item.get("effort"))
            if found.model not in models:
                raise PoolError(f"{found.model} is used but not listed")
            if found.effort is not None and found.effort not in models[found.model].efforts:
                raise PoolError(f"{found.model} does not support effort {found.effort}")
            return found

        pool = Pool(
            version=str(raw["version"]),
            basis=str(raw["basis"]),
            models=models,
            safe_default=choice(raw["safe_default"]),
            high_risk=tuple(choice(c) for c in raw["high_risk"]),
            tasks={str(k): tuple(choice(c) for c in v) for k, v in raw["tasks"].items()},
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise PoolError(f"cannot read the model pool: {type(exc).__name__}") from exc
    if len(models) != len(listed) or "auto" in models:
        raise PoolError("model ids must be unique, and 'auto' is reserved")
    if not pool.high_risk or not all(pool.tasks.values()):
        raise PoolError("every task, and high risk, needs at least one model")
    return pool
