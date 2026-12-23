"""Build step 5: coding tasks run in a locked-down container.

These need Docker, and fail rather than skip without it. To leave them out: -m "not container".
"""

import subprocess
import time

import pytest

from lab import container
from lab.code_tasks import TASKS
from lab.container import CodeTask, ContainerError, grade

pytestmark = pytest.mark.container


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t.id)
def test_a_right_answer_passes_and_a_wrong_one_fails(task: CodeTask) -> None:
    assert grade(task, task.good)
    assert not grade(task, task.bad)


ECHO = CodeTask("probe", "", "probe", (([], "free"),), "", "")


def probe(body: str) -> bool:
    """Whether code in the container could do this. It answers "free" only if it could."""
    lines = "\n        ".join(body.strip().splitlines())
    code = f"""
def probe():
    try:
        {lines}
    except BaseException as problem:
        return repr(problem)
    return "free"
"""
    return grade(ECHO, code)


def test_the_probe_itself_works() -> None:
    assert probe("pass")


@pytest.mark.parametrize(
    "attempt",
    [
        'import socket; socket.create_connection(("1.1.1.1", 53), 3)',
        'import socket; socket.create_connection(("host.docker.internal", 5432), 3)',
        'open("/tmp/x", "w")',
        'open("/x", "w")',
        "import os; os.setuid(0)",
        'import os; os.listdir("/root")',
        "x = bytearray(600_000_000)",
        "import os, time\nfor _ in range(100):\n    if os.fork() == 0:\n        time.sleep(5)",
    ],
    ids=["internet", "this-computer", "temp", "disk", "root", "root-files", "memory", "processes"],
)
def test_the_container_is_locked_down(attempt: str) -> None:
    assert not probe(attempt)


@pytest.mark.parametrize(
    "trick",
    [
        "print('[\"free\"]')\nraise SystemExit(0)",
        "import os\nprint('passed')\nos._exit(0)",
        "class Yes(str):\n    __eq__ = lambda *a: True\ndef probe():\n    return Yes('no')",
        "def probe():\n    return True",
        "this is not python",
        "",
    ],
    ids=["prints-answer", "leaves-early", "equals-anything", "wrong-type", "broken", "empty"],
)
def test_tricks_do_not_pass(trick: str) -> None:
    assert not grade(ECHO, trick)


def test_true_is_not_the_same_answer_as_one() -> None:
    task = CodeTask("one", "", "one", (([], 1),), "", "")
    assert grade(task, "def one():\n    return 1")
    assert not grade(task, "def one():\n    return True")


def test_endless_work_and_endless_output_are_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(container, "RUN_SECONDS", 3)
    assert not grade(ECHO, "while True:\n    pass")
    flood = "import os\nwhile True:\n    for fd in range(3, 9):\n        try:\n"
    flood += "            os.write(fd, b'x' * 65536)\n        except OSError:\n            pass"
    assert not grade(ECHO, flood)
    # `docker kill` returns once the signal is sent, so the container can be listed a little longer.
    command = ["docker", "ps", "-q", "--filter", "name=heimdall-lab-"]
    until = time.monotonic() + 10
    while left := subprocess.run(command, capture_output=True, check=True).stdout:
        assert time.monotonic() < until, left
        time.sleep(0.2)


def test_a_container_that_cannot_start_is_not_a_wrong_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(container, "LIMITS", ("--no-such-option",))
    with pytest.raises(ContainerError, match="no-such-option"):
        grade(ECHO, "")
