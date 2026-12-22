"""Run untrusted code in a locked-down container and compare its answers outside it.

The container receives the solution and the inputs, never the expected answers. So code that
reads its surroundings, prints "passed" or exits early gains nothing.
"""

import json
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from threading import Timer
from typing import Any

# The same Python image as the gateway's Dockerfile.
IMAGE = (
    "python:3.12-slim-trixie"
    "@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14"
)
START_SECONDS = 120  # The first run may have to download the image.
RUN_SECONDS = 10
STOP_SECONDS = 30
MOST_OUTPUT = 1_000_000
READY = b"ready\n"
LIMITS = (
    "--network=none",
    "--read-only",
    "--user=65534:65534",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--memory=256m",
    "--memory-swap=256m",
    "--cpus=1",
    "--pids-limit=32",
    "--log-driver=none",
)
# Runs inside the container. Anything the solution prints is thrown away.
INSIDE = """
import json, os, sys
job = json.load(sys.stdin)
out = os.fdopen(os.dup(1), "w")
out.write("ready\\n"); out.flush()
quiet = os.open(os.devnull, os.O_WRONLY)
os.dup2(quiet, 1); os.dup2(quiet, 2)
space = {"__name__": "solution"}
exec(job["solution"], space)
answers = [space[job["function"]](*call) for call in job["calls"]]
out.write(json.dumps(answers)); out.flush()
"""


class ContainerError(Exception):
    """The container did not start. This says nothing about the solution."""


@dataclass(frozen=True)
class CodeTask:
    id: str
    prompt: str
    function: str
    cases: tuple[tuple[list[Any], Any], ...]
    """Arguments and the expected answer, both plain JSON values."""
    good: str
    bad: str
    """A believable wrong answer, which the cases must catch."""


def grade(task: CodeTask, solution: str) -> bool:
    """Whether the solution gives the expected answer in every case."""
    job = {
        "solution": solution,
        "function": task.function,
        "calls": [args for args, _ in task.cases],
    }
    try:
        answers = json.loads(_run(json.dumps(job).encode()))
    except (ValueError, RecursionError):
        return False  # It crashed, ran out of time or memory, or answered nonsense.
    # Compared as text, because Python treats True, 1 and 1.0 as equal.
    return json.dumps(answers) == json.dumps([expected for _, expected in task.cases])


def _run(job: bytes) -> bytes:
    name = f"heimdall-lab-{uuid.uuid4().hex}"
    command = ["docker", "run", "--rm", "--interactive", f"--name={name}", *LIMITS, IMAGE]

    def stop() -> None:
        # Ours first: Docker can wait for its output to be read before it ends a container.
        process.kill()
        subprocess.run(  # noqa: S603
            ["docker", "kill", name],  # noqa: S607
            capture_output=True,
            check=False,
            timeout=STOP_SECONDS,
        )

    with (
        tempfile.TemporaryFile() as errors,
        subprocess.Popen(  # noqa: S603
            [*command, "python", "-I", "-c", INSIDE],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=errors,
        ) as process,
    ):
        assert process.stdin and process.stdout  # noqa: S101
        timer = Timer(START_SECONDS, stop)
        timer.start()
        try:
            try:
                process.stdin.write(job)
                process.stdin.close()
            except OSError:
                pass  # It did not start. The missing "ready" line reports that below.
            started = process.stdout.readline() == READY
            timer.cancel()
            if not started:
                process.wait()
                errors.seek(0)
                raise ContainerError(errors.read(500).decode(errors="replace").strip())
            timer = Timer(RUN_SECONDS, stop)
            timer.start()
            answer = process.stdout.read(MOST_OUTPUT + 1)
            if len(answer) > MOST_OUTPUT:
                stop()
                return b""
            return answer
        finally:
            timer.cancel()
