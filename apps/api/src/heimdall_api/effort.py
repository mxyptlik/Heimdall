"""How hard a model thinks: what more of it costs, and what less of it loses.

A model at low effort and the same model at max are two different choices.
"""

from collections.abc import Mapping

STEPS: Mapping[str, int] = {
    "none": 0,
    "minimal": 1,
    "low": 2,
    "medium": 3,
    "high": 4,
    "xhigh": 5,
    "max": 6,
}
DEFAULT_STEP = STEPS["medium"]
"""Most makers say theirs think at medium when nothing is asked. Some say high."""
LOWEST_UNTESTED = STEPS["low"]
"""Below this a model hardly thinks, so scores with thinking say too little about it."""
SHARE: Mapping[int, float] = {0: 0.0, 1: 0.1, 2: 0.2, 3: 0.5, 4: 0.8, 5: 0.95, 6: 0.95}
"""Of the thinking allowed, how much each step uses. OpenRouter publishes these shares:
https://openrouter.ai/docs/use-cases/reasoning-tokens"""
FULL_THINKING = 6000
"""Tokens of thinking for one ordinary request at full effort. From one comparison only: GPT-5.5 on
LiveSQLBench, where xhigh cost about 4,400 output tokens a task more than low. To be replaced by
our own records."""
LOSS_PER_STEP = 0.1
"""Strength lost for each step below the one tested. Only three models have public scores at
several efforts, and they lost less than this. On hidden scores 0.1 did no harm; 0.15 did."""


ROOM_TO_THINK = 8000
"""With a lower output limit, long thinking could leave no room for the answer."""
LONG_THINKING = frozenset({"max", "xhigh", "high"})


def that_fits(effort: str | None, limit: int, accepts: frozenset[str]) -> str | None:
    """Less thinking than was chosen, when a long think would eat the answer."""
    if effort not in LONG_THINKING or limit >= ROOM_TO_THINK:
        return effort
    return next((e for e in ("medium", "low") if e in accepts), effort)


def step(effort: str | None) -> int:
    return DEFAULT_STEP if effort is None else STEPS.get(effort, DEFAULT_STEP)


def loss(tested: str | None, used: str | None) -> float:
    """No credit is given for more effort than was tested."""
    return LOSS_PER_STEP * max(0, step(tested) - step(used))


def likely_output(answer: int, effort: str | None, *, thinks: bool, limit: int | None) -> int:
    """Thinking is billed as output, and shares the caller's limit with the answer."""
    total = answer + (round(FULL_THINKING * SHARE[step(effort)]) if thinks else 0)
    return total if limit is None else min(total, limit)
