import sys

from . import embedllm
from .code_tasks import TASKS
from .container import grade
from .replay import replay
from .report import render

USAGE = """usage: python -m lab <command>

  fetch    download the recorded results again (about 555 MB, nothing large is kept)
  replay   score the router and the baselines on them, and write the report
  tasks    check every coding task against its right and wrong answer (needs Docker)
"""
REPORT = embedllm.RECORDED.with_name("embedllm.md")


def main(command: str) -> int:
    if command == "fetch":
        embedllm.fetch()
    elif command == "replay":
        text = render(replay(embedllm.load()))
        REPORT.write_text(text, encoding="utf-8", newline="\n")
        print(text)
    elif command == "tasks":
        wrong = [t.id for t in TASKS if not grade(t, t.good) or grade(t, t.bad)]
        print(f"{len(TASKS) - len(wrong)} of {len(TASKS)} tasks tell right from wrong", *wrong)
        return bool(wrong)
    else:
        print(USAGE)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(" ".join(sys.argv[1:])))
