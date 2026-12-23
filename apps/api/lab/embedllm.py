"""Recorded results from the public EmbedLLM dataset: which model got which question right.

The dataset is Apache-2.0 (https://huggingface.co/datasets/RZ412/EmbedLLM). The two files used
are about 555 MB, so they are read as they arrive. Only results are kept, never question text.

Decision models have to read the questions, so `texts` fetches those separately (20 MB). They
stay on this computer and are never committed.
"""

import csv
import hashlib
import io
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx

csv.field_size_limit(10_000_000)  # Some questions are longer than the usual limit.

RECORDED = Path(__file__).parent / "embedllm.csv"
REVISION = "266ae3e180ccb533c86afc9cfb2f5db99d171aea"
FILES = {
    "fit": ("val.csv", "802f312809e7c7086233510b3c1e12619ab72051e06664ebb8bff24cf0f67fce"),
    "test": ("test.csv", "385e701c97e65285e6c687164a8ebd63e0afa3ea70b28cca0092d601c3d9d72a"),
}
QUESTIONS_FILE = Path(__file__).parent / "questions.local.csv"
QUESTIONS_SHA = "024a43fd073dda8d37c9dae0590fc42faf5f5538f3d5efb11aa5657afc96d1f2"
BASE = f"https://huggingface.co/datasets/RZ412/EmbedLLM/resolve/{REVISION}"


class DataError(Exception):
    pass


@dataclass(frozen=True)
class Question:
    id: str
    task: str
    input_bytes: int
    right: frozenset[str]
    """The models that answered it correctly."""


@dataclass(frozen=True)
class Recorded:
    models: tuple[str, ...]
    fit: tuple[Question, ...]
    """For choosing models. Never used for scoring."""
    test: tuple[Question, ...]
    """For scoring. Never used for choosing."""


def _lines(url: str, sha256: str) -> Iterator[str]:
    """Lines of a remote file. Fails at the end if it was not the expected file."""
    digest, rest = hashlib.sha256(), b""
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as reply:
        reply.raise_for_status()
        for part in reply.iter_bytes():
            digest.update(part)
            *whole, rest = (rest + part).split(b"\n")
            yield from (line.decode() + "\n" for line in whole)
    if rest:
        yield rest.decode()
    if digest.hexdigest() != sha256:
        raise DataError(f"{url} is not the file this lab was built with")


def collect(lines: Iterable[str]) -> tuple[list[str], list[Question], int]:
    """The models, the questions, and how many questions were left out.

    About one question in seven was recorded more than once, sometimes with different results.
    All of those are left out: keeping only the ones that agree would favour easy questions.
    """
    seen: dict[str, tuple[str, int]] = {}
    marks: dict[str, dict[str, bool]] = {}
    repeated: set[str] = set()
    for row in csv.DictReader(lines):
        key, label = row["prompt_id"], row["label"]
        if label not in ("0", "1"):
            raise DataError(f"question {key} has an unclear result")
        about = (row["category"].lower().replace("_", "-"), len(row["prompt"].encode()))
        given = marks.setdefault(key, {})
        if row["model_name"] in given or seen.setdefault(key, about) != about:
            repeated.add(key)
        given[row["model_name"]] = label == "1"
    models = sorted({name for given in marks.values() for name in given})
    if any(len(given) != len(models) for given in marks.values()):
        raise DataError("some results are missing")
    kept = [
        Question(key, *seen[key], frozenset(name for name, right in given.items() if right))
        for key, given in marks.items()
        if key not in repeated
    ]
    return models, kept, len(repeated)


def save(path: Path, models: list[str], parts: dict[str, list[Question]]) -> None:
    """One row per question. `right` has one digit per model, in the order of the header."""
    with path.open("w", encoding="utf-8", newline="") as file:
        out = csv.writer(file, lineterminator="\n")
        out.writerow(["part", "id", "task", "input_bytes", " ".join(models)])
        for part, questions in parts.items():
            for q in questions:
                right = "".join("1" if m in q.right else "0" for m in models)
                out.writerow([part, q.id, q.task, q.input_bytes, right])


def load(path: Path = RECORDED) -> Recorded:
    with path.open(encoding="utf-8", newline="") as file:
        rows = csv.reader(file)
        models = next(rows)[4].split()
        parts: dict[str, list[Question]] = {"fit": [], "test": []}
        for part, key, task, size, right in rows:
            who = frozenset(m for m, digit in zip(models, right, strict=True) if digit == "1")
            parts[part].append(Question(key, task, int(size), who))
    if {q.id for q in parts["fit"]} & {q.id for q in parts["test"]}:
        raise DataError("a question is used both for choosing and for scoring")
    return Recorded(tuple(models), tuple(parts["fit"]), tuple(parts["test"]))


def fetch(path: Path = RECORDED) -> None:
    found = {part: collect(_lines(f"{BASE}/{name}", sha)) for part, (name, sha) in FILES.items()}
    models = found["fit"][0]
    if models != found["test"][0]:
        raise DataError("the two files cover different models")
    save(path, models, {part: questions for part, (_, questions, _) in found.items()})
    for part, (_, questions, left_out) in found.items():
        print(f"{part}: kept {len(questions)} questions, left out {left_out} recorded repeatedly")


def texts(questions: Iterable[Question], path: Path = QUESTIONS_FILE) -> dict[str, str]:
    """The words of each question, fetched once and checked every time."""
    if not path.exists():
        whole = "".join(_lines(f"{BASE}/question_order.csv", QUESTIONS_SHA))
        path.write_text(whole, encoding="utf-8", newline="")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != QUESTIONS_SHA:
        raise DataError(f"{path} is not the file this lab was built with. Delete it and retry")
    rows = csv.DictReader(io.StringIO(content.decode(), newline=""))
    found = {row["prompt_id"]: row["prompt"] for row in rows}
    wanted = {q.id: q.input_bytes for q in questions}
    if any(len(found.get(key, "").encode()) != size for key, size in wanted.items()):
        raise DataError("a question does not match its recorded result")
    return {key: found[key] for key in wanted}
