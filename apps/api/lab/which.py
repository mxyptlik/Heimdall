"""Answer "which model for this task, and why?" from the scorecard. Free: it calls no model."""

import json
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from heimdall_api.gates import Needs, Rules, State, find_replaced
from heimdall_api.ranking import EffortRanker, Ranker, Task, read_scores
from heimdall_api.shortlist import Place, Shortlist, shortlist
from heimdall_api.value import CLOSENESS, DEFAULT, PASS_MARK, pick

from .scorecard import FILE

Json = dict[str, Any]


def load_cards() -> list[Json]:
    cards: list[Json] = json.loads(FILE.read_text(encoding="utf-8"))["models"]
    return cards


def families(cards: list[Json]) -> dict[str, str]:
    return {c["model_id"]: f"{c['provider']}/{c['family']}" for c in cards}


def make_ranker(cards: list[Json]) -> Ranker:
    return Ranker(read_scores(cards), families(cards))


def which(task: Task, needs: Needs, rules: Rules, cards: list[Json]) -> Shortlist:
    state = State(today=datetime.now(UTC).date(), replaced=find_replaced(cards))
    accepts = {c["model_id"]: frozenset(c["supports"]["effort_levels"] or ()) for c in cards}
    ranker = EffortRanker(make_ranker(cards), accepts)
    return shortlist(task, needs, rules, state, cards, ranker)


def _most(p: Place) -> float | None:
    return p.likely_usd


def _usd(cost: float | None) -> str:
    return "unknown" if cost is None else f"${cost:.4f}"


def render_picks(found: Shortlist) -> list[str]:
    """What the best-value rule chooses under each setting."""
    lines = [
        "| Setting | Picks | Effort | Cautious | Likely cost | Why | Passed, close | Then |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for setting in CLOSENESS:
        chosen = pick(found, setting, _most)
        if chosen is None:
            continue
        p = chosen.place
        lines.append(
            f"| {setting}{' (default)' if setting == DEFAULT else ''} | {p.who.model}"
            f" | {p.who.effort or 'default'} | {p.estimate.cautious:.2f} | {_usd(p.likely_usd)}"
            f" | {chosen.reason.replace('_', ' ')} | {chosen.passed}, {chosen.close}"
            f" | {', '.join(b.who.model for b in chosen.backups) or '-'} |"
        )
    return lines


def render(task: Task, needs: Needs, found: Shortlist, rows: int = 12) -> str:
    lines = [f"# {task.id}: {task.does}", ""]
    if not found.order:
        blame = ", ".join(found.rules_to_blame()[:5])
        return "\n".join([*lines, f"Every model is ruled out. Main reasons: {blame}."])
    if not task.tests:
        lines += ["No public test measures this task itself, so every place is an estimate.", ""]
    lines += [
        f"{len({p.who.model for p in found.order})} models may be used. "
        f"{len(found.out)} are ruled out.",
        "",
        f"For {needs.input_tokens:,} tokens in and an answer of {needs.output_tokens:,}"
        f"{', with tools' if needs.tools else ''}.",
        "Strength 0 is an average scored model. Cautious is strength minus the usual error. The",
        "price counts the likely thinking at each effort, and the picks compare it. A model passes",
        f"at {PASS_MARK} cautious.",
        "",
        *render_picks(found),
        "",
        "In order: nothing against them first, then the strongest.",
        "",
        "| | Model | Effort | Cautious | Strength | Based on | Likely cost | Against it |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for n, p in enumerate(found.order[:rows], 1):
        based: str = p.estimate.evidence
        if p.estimate.tests:
            based += ": " + ", ".join(p.estimate.tests)
        against = ", ".join(r.name for r in p.against) or "-"
        lines.append(
            f"| {n} | {p.who.model} | {p.who.effort or 'default'}"
            f" | {p.estimate.cautious:.2f} | {p.estimate.strength:.2f} | {based}"
            f" | {_usd(p.likely_usd)} | {against} |"
        )
    why = Counter(r.name for rs in found.out.values() for r in rs if r.strength == "never")
    lines += ["", "Ruled out (a model can have several reasons):"]
    lines += [f"- {name}: {n}" for name, n in why.most_common()]
    return "\n".join(lines)
