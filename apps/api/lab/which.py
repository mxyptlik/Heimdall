"""Answer "which model for this task, and why?" from the scorecard. Free: it calls no model."""

import json
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from heimdall_api.gates import Needs, Rules, State, find_replaced
from heimdall_api.ranking import Ranker, Task, read_scores
from heimdall_api.shortlist import Shortlist, shortlist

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
    return shortlist(task, needs, rules, state, cards, make_ranker(cards))


def render(task: Task, needs: Needs, found: Shortlist, rows: int = 12) -> str:
    lines = [f"# {task.id}: {task.does}", ""]
    if not found.order:
        blame = ", ".join(found.rules_to_blame()[:5])
        return "\n".join([*lines, f"Every model is ruled out. Main reasons: {blame}."])
    if not task.tests:
        lines += ["No public test measures this task itself, so every place is an estimate.", ""]
    lines += [
        f"{len(found.close)} of {len(found.order)} are close to the best. "
        f"{len(found.out)} models are ruled out.",
        "",
        f"For a request of {needs.input_tokens:,} tokens in and up to {needs.output_tokens:,} out"
        f"{', with tools' if needs.tools else ''}.",
        "Strength 0 is an average scored model. Cautious is strength minus the usual error. The",
        "price is the most one such request could cost. Which of the close ones is best value is",
        "not decided here.",
        "",
        "| | Model | Effort tested | Cautious | Strength | Based on | Most it costs | Against it |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for n, p in enumerate(found.order[:rows], 1):
        based: str = p.estimate.evidence
        if p.estimate.tests:
            based += ": " + ", ".join(p.estimate.tests)
        against = ", ".join(r.name for r in p.against) or "-"
        lines.append(
            f"| {n}{' close' if p.close else ''} | {p.who.model} | {p.who.effort or 'default'}"
            f" | {p.estimate.cautious:.2f} | {p.estimate.strength:.2f} | {based}"
            f" | ${p.most_usd or 0:.4f} | {against} |"
        )
    why = Counter(r.name for rs in found.out.values() for r in rs if r.strength == "never")
    lines += ["", "Ruled out (a model can have several reasons):"]
    lines += [f"- {name}: {n}" for name, n in why.most_common()]
    return "\n".join(lines)
