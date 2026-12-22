"""Write a replay as a page a person can check."""

from collections.abc import Sequence

from .replay import MARGIN, OUTPUT_TOKENS, USD_PER_BILLION_PARAMETERS, Report, Score
from .stats import Interval


def _table(rows: Sequence[Sequence[str]]) -> list[str]:
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = [
        "| " + " | ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)) + " |" for r in rows
    ]
    return [lines[0], "| " + " | ".join("-" * w for w in widths) + " |", *lines[1:]]


def _range(found: Interval | None, scale: float, digits: int, sign: str = "") -> str:
    if found is None:
        return "no success"
    value, low, high = (
        f"{x * scale:{sign}.{digits}f}" for x in (found.value, found.low, found.high)
    )
    return f"{value} ({low} to {high})"


def _shown(model: str) -> str:
    return f"`{model.replace('__', '/')}`"


def _row(score: Score, best: Score) -> list[str]:
    same = score is best
    return [
        score.name,
        _range(score.success, 100, 1),
        "-" if same else _range(score.difference, 100, 1, "+"),
        _range(score.cost_per_success, 1_000_000, 2),
        "-" if same else _range(score.cost_ratio, 100, 0),
    ]


def verdict(report: Report) -> str:
    router, best = report.scores[0], report.scores[1]
    if router.beats_best:
        return "Routing wins: it is cheaper for each success and not measurably worse."
    if router.difference.high < 0:
        why = "routing succeeded less often"
    elif router.difference.low < -MARGIN:
        why = "routing may succeed too much less often"
    else:
        why = "routing is not clearly cheaper"
    return f"Use one model, {_shown(next(iter(best.used)))}: {why}."


def render(report: Report) -> str:
    chosen = report.plan
    models = [["Model", "Billions of parameters", "Used by the router, %"]] + [
        [_shown(m), f"{size:g}", f"{100 * report.scores[0].used.get(m, 0):.1f}"]
        for m, size in chosen.sizes.items()
    ]
    head = ["Way of choosing", "Success, %", "Against best model, points"]
    head += ["Cost per million successes, $", "Cost against best model, %"]
    return "\n".join(
        [
            "# Replay of recorded results: EmbedLLM",
            "",
            "Written by `python -m lab replay`. Do not edit.",
            "",
            f"**{verdict(report)}**",
            "",
            f"Models and rules were chosen on {report.fit_questions:,} questions and scored on "
            f"{report.questions:,} others, in {report.tasks} kinds of task. "
            "Ranges are 95% intervals.",
            "",
            *_table([head, *(_row(s, report.scores[1]) for s in (*report.scores, report.perfect))]),
            "",
            "- **Shuffled** uses the same models as often as the router, on random questions. A "
            "router that is no better than this has learned nothing about the questions.",
            "- **Perfect choice** knows the answers beforehand, so it shows the most to gain.",
            "- Routing wins only if its cost range is below 100% and its success range is no "
            f"lower than -{100 * MARGIN:g} points.",
            "",
            "## Models",
            "",
            *_table(models),
            "",
            "## What this does not show",
            "",
            "- **These are old, small, open models.** The result tests the method, not the models "
            "Heimdall uses.",
            "- **Prices are assumed.** The dataset has none, so a model costs "
            f"${USD_PER_BILLION_PARAMETERS:g} per million tokens for each billion parameters, with "
            f"{OUTPUT_TOKENS} output tokens for each answer.",
            "- **The kind of task is given.** A real request does not say which test it came from.",
            "- **Mostly short questions with one right answer.** Not coding, tools or long chats.",
            "- Retries, routing calls and lost cache are not in these costs.",
            "",
            "Source: [EmbedLLM](https://huggingface.co/datasets/RZ412/EmbedLLM), Apache-2.0. Only "
            "results are stored here, not questions.",
            "",
        ]
    )
