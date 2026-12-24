import asyncio
import os
import sys
from decimal import Decimal, InvalidOperation

from heimdall_api.catalog import load_catalog
from heimdall_api.gates import Needs, Rules
from heimdall_api.money import nanos_to_usd, usd_to_nanos
from heimdall_api.ranking import load_tasks, read_scores

from . import embedllm, scorecard, which
from .ask import ANSWERS, CANDIDATES, ask, in_order, load
from .check_ranking import check
from .code_tasks import TASKS
from .compare import compare
from .container import grade
from .gain import gain
from .replay import replay
from .report import render, render_decisions

USAGE = """usage: python -m lab <command>

  fetch    download the recorded results again (about 555 MB, nothing large is kept)
  replay   score the router and the baselines on them, and write the report
  tasks    check every coding task against its right and wrong answer (needs Docker)
  compare  score the decision models on their saved answers, and write the report
  scorecard
           fill the card of every model OpenRouter lists. Free, but needs OPENROUTER_API_KEY
  which <task>
           say which models suit a kind of work, why, and what each setting picks.
           Without a task, list the tasks
  check-ranking
           hide real scores, rank without them, and show how far off it was
  gain     hide each public test, choose without it, and show what choosing by task gains
  ask <model> <limit in dollars> [how many questions]
           put the questions to a decision model. THIS SPENDS MONEY, never above the limit.
           Needs OPENROUTER_API_KEY. Run it again to continue where it stopped.

decision models: """ + ", ".join(CANDIDATES)
REPORT = embedllm.RECORDED.with_name("embedllm.md")
DECISIONS = embedllm.RECORDED.with_name("decisions.md")


def put_questions(model: str, limit: str, count: str | None = None) -> int:
    try:
        most, wanted = Decimal(limit), None if count is None else int(count)
        if model not in CANDIDATES or not 0 <= most <= 5 or (wanted is not None and wanted < 1):
            raise ValueError
    except (InvalidOperation, ValueError):
        print("Give a listed model, a limit from 0 to 5 dollars and a number of questions.")
        return 2
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        print("OPENROUTER_API_KEY is not set.")
        return 2
    recorded = embedllm.load()
    questions = in_order((*recorded.fit, *recorded.test))[:wanted]
    texts = embedllm.texts(questions)
    done = asyncio.run(ask(model, key, questions, texts, usd_to_nanos(most)))
    print(f"{done.answered} answered, {done.left} left, ${nanos_to_usd(done.spent_nanos)} spent")
    if done.stopped:
        print(f"Stopped: {done.stopped}")
    return bool(done.left)


def main(arguments: list[str]) -> int:
    match arguments:
        case ["fetch"]:
            embedllm.fetch()
        case ["replay"]:
            text = render(replay(embedllm.load()))
            REPORT.write_text(text, encoding="utf-8", newline="\n")
            print(text)
        case ["compare"]:
            answers = [load(path) for path in sorted(ANSWERS.glob("*.jsonl"))]
            text = render_decisions(compare(embedllm.load(), answers))
            DECISIONS.write_text(text, encoding="utf-8", newline="\n")
            print(text)
        case ["scorecard"]:
            key = os.environ.get("OPENROUTER_API_KEY")
            if not key:
                print("OPENROUTER_API_KEY is not set.")
                return 2
            cards = asyncio.run(scorecard.fetch(key))
            scorecard.save(cards)
            print(f"{len(cards)} models, {sum(bool(c['scores']) for c in cards)} with scores")
        case ["which"]:
            print("\n".join(f"{t.id:22}{t.does}" for t in load_tasks().values()))
        case ["which", name]:
            task = load_tasks().get(name)
            if task is None:
                print(f"No task is called {name}. Run `which` without a name to see them.")
                return 2
            needs = Needs(input_tokens=20_000, tools=True)
            print(which.render(task, needs, which.which(task, needs, Rules(), which.load_cards())))
        case ["check-ranking"]:
            cards = which.load_cards()
            found = check(read_scores(cards), which.families(cards), list(load_tasks().values()))
            print(found.render())
        case ["gain"]:
            cards, usable = which.load_cards(), load_catalog()
            for hide in ("test", "source", "nothing"):
                print(f"\nHidden from the choice: {hide}\n")
                print(gain(read_scores(cards), which.families(cards), usable, hide).render())
        case ["ask", model, limit]:
            return put_questions(model, limit)
        case ["ask", model, limit, count]:
            return put_questions(model, limit, count)
        case ["tasks"]:
            wrong = [t.id for t in TASKS if not grade(t, t.good) or grade(t, t.bad)]
            print(f"{len(TASKS) - len(wrong)} of {len(TASKS)} tasks tell right from wrong", *wrong)
            return bool(wrong)
        case _:
            print(USAGE)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
