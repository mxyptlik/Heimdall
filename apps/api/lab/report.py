"""Write a replay as a page a person can check."""

from collections.abc import Sequence

from .compare import Comparison, Row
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


def _decision_row(row: Row) -> list[str]:
    return [
        f"`{row.name}`" if "/" in row.name else row.name,
        f"{100 * row.success:.1f}",
        _range(row.difference, 100, 1, "+"),
        _range(row.cost_ratio, 100, 0),
        _range(row.lift, 100, 1, "+"),
        f"{100 * row.fee_share:.1f}",
    ]


def decision_verdict(found: Comparison) -> str:
    blind = "Even always recognising the kind of work fails this test, so this data cannot tell."
    if found.picked is None:
        waiting = "Not decided: no decision model has answered every question yet."
        return waiting if found.can_tell else f"{waiting} {blind}"
    if found.passes:
        return f"Use `{found.picked}`: it beats the task table and shuffled choices."
    won = next(r for r in found.hidden if r.name == found.picked)
    missed = [
        *([] if won.beats_table else ["the task table"]),
        *([] if won.beats_shuffled else ["shuffled choices"]),
    ]
    failed = f"the best one, `{found.picked}`, does not clearly beat {' or '.join(missed)}."
    if found.can_tell:
        return f"Use no decision model: {failed}"
    return f"Not shown: {failed} {blind}"


def render_decisions(found: Comparison) -> str:
    head = ["Described by", "Success, %", "Against best model, points"]
    head += ["Cost against best model, %", "Against shuffled, points", "Its fee, % of cost"]
    lines = [
        "# Comparison of decision models",
        "",
        "Written by `python -m lab compare`. Do not edit.",
        "",
        f"**{decision_verdict(found)}**",
        "",
        "## Work it has not seen",
        "",
        f"Each of {found.subjects} subjects is hidden in turn, and the rules for it are learned "
        "from the others. The models and the best single model stay the same. This decides.",
        "",
        *_table([head, *map(_decision_row, found.hidden)]),
        "",
        "- **To pass**, the cost range must be below 100%, the success range no lower than "
        f"-{100 * MARGIN:g} points, and the range against shuffled above 0.",
        "- **Task table** knows nothing about a hidden subject, so it always uses the best model.",
        "- **Length** is free. A decision model that does no better than this is not worth paying.",
        "- **Nothing** describes no question: it uses the cheapest model that did nearly as well "
        "as the best one overall.",
        "- **Controls** are not decision models. They show the best and worst that recognising the "
        "kind of work could do here. The kinds were sorted by hand.",
        f"- The decision model is picked on {found.fit_questions:,} questions and judged on "
        f"{found.questions:,} others.",
        "- Ranges are 95% intervals. Each subject counts as one piece of evidence, so they are "
        "wider than in the [replay](embedllm.md).",
        "",
        "## Work it has seen",
        "",
        "Rules are learned from every subject. The task table is told the exact task, which a "
        "real request rarely says. Ranges here count each question, as in the replay.",
        "",
        *_table([head, *map(_decision_row, found.known)]),
        "",
        "## The decision models",
        "",
    ]
    if found.asked:
        rows = [["Asked for", "Answered by", "Typical ms", "Slow ms", "Paid, $", "Declined"]]
        rows += [
            [
                f"`{a.name}`",
                f"`{a.version}`",
                f"{a.typical_ms:.0f}",
                f"{a.slow_ms:.0f}",
                f"{a.cost:.4f}",
                str(a.declined),
            ]
            for a in found.asked
        ]
        lines += [*_table(rows), ""]
    else:
        lines += ["None has answered every question yet.", ""]
    lines += [f"- `{name}` has answered only {n:,}." for name, n in found.unfinished.items()]
    lines += [""] if found.unfinished else []
    lines += [
        "## What this does not show",
        "",
        "- The limits of the [replay](embedllm.md) apply here too: old models, assumed prices and "
        "short questions.",
        "- Fees are real but the models' prices are assumed, so the fee's share is a rough guide.",
        "- Risk and the need for tools are not tested: these questions have neither.",
        "",
    ]
    return "\n".join(lines)
