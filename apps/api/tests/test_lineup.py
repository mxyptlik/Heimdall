"""What is remembered between requests must never change a choice."""

import random
import time
from datetime import date
from functools import partial
from typing import Any

import pytest

from heimdall_api.catalog import Catalog, load_catalog
from heimdall_api.errors import ApiError
from heimdall_api.live import LiveRouter
from heimdall_api.preferences import Preferences
from heimdall_api.routing import COOLDOWN_S, Pin

from .test_step3 import asking

TODAY = date(2026, 12, 24)


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog()


def outcome(router: LiveRouter, *about: Any) -> Any:
    try:
        return router.decide(*about)
    except ApiError as exc:
        return exc.code, exc.message


def test_a_router_that_remembers_chooses_like_a_new_one(catalog: Catalog) -> None:
    rng, now = random.Random(7), 1000.0
    used = LiveRouter(catalog, lambda: now, lambda: TODAY)
    names = sorted(catalog.models)
    wishes = [
        Preferences(),
        Preferences(models=frozenset(rng.sample(names, 5))),
        Preferences(blocked=frozenset(rng.sample(names, 200)), no_training=True),
    ]
    down: dict[str, float] = {}
    for _ in range(120):
        if rng.random() < 0.2:
            down[rng.choice(names)] = now
            used.rest(list(down)[-1])
        now += rng.choice([0, 1, COOLDOWN_S + 1])
        about = (
            asking(
                task=rng.choice([None, "write", "change-codebase"]),
                high_risk=rng.random() < 0.1,
                input_bytes=rng.choice([400, 90_000, 520_000, 1_600_000, 7_000_000]),
                output_limit=rng.choice([None, 500, 7999, 8000]),
                effort=rng.choice([None, None, "low", "max"]),
                tools=rng.choice([0, 4]),
                assistant_turns=2,
            ),
            rng.choice([None, Pin(rng.choice(names), None, "write", 60)]),
            rng.choice(wishes),
            rng.choice([None, "best", "save"]),
            rng.choice([None, 10**12, 10**8]),
        )
        new = LiveRouter(catalog, partial(float, now), lambda: TODAY)
        for model, since in down.items():
            if since + COOLDOWN_S > now:
                new._resting[model] = since + COOLDOWN_S
        assert outcome(used, *about) == outcome(new, *about)


def test_every_length_between_two_limits_is_alike(catalog: Catalog) -> None:
    """A limit that was left out would give long requests the choice made for shorter ones."""
    router = LiveRouter(catalog, today=lambda: TODAY)
    for limit in router._lineups._limits(1000)[::6]:
        for tokens in (limit - 1, limit, limit + 1):
            if tokens < 1:
                continue
            asked = asking(task="write", input_bytes=tokens * 4)
            seen = outcome(router, asked, None, Preferences())
            fresh = LiveRouter(catalog, today=lambda: TODAY)
            assert seen == outcome(fresh, asked, None, Preferences())


def test_choosing_again_is_quick(catalog: Catalog) -> None:
    """It takes about 0.3 ms. It took 33 ms when every request judged every model again."""
    router = LiveRouter(catalog)
    times = []
    for n in range(200):
        asked = asking(task="write", tools=5, input_bytes=9000 + n)
        start = time.thread_time()  # Processor time: a busy machine does not count.
        router.decide(asked, None, Preferences(), None, 10**12)
        times.append(time.thread_time() - start)
    assert sorted(times)[100] < 0.005
