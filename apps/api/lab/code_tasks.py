"""Small coding tasks written for Heimdall, each with a right and a believable wrong answer."""

from .container import CodeTask

TASKS = (
    CodeTask(
        id="merge-ranges",
        prompt="Write merge_ranges(ranges). Each range is [start, end]. Return the ranges sorted "
        "by start, with any that overlap or touch joined together.",
        function="merge_ranges",
        cases=(
            ([[[1, 3], [2, 5]]], [[1, 5]]),
            ([[[1, 10], [2, 3], [4, 5]]], [[1, 10]]),
            ([[[5, 6], [1, 2], [2, 4]]], [[1, 4], [5, 6]]),
            ([[]], []),
        ),
        good="""
def merge_ranges(ranges):
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged
""",
        bad="""
def merge_ranges(ranges):
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = end
        else:
            merged.append([start, end])
    return merged
""",
    ),
    CodeTask(
        id="parse-duration",
        prompt='Write parse_duration(text). Turn text such as "1h30m" or "45s" into seconds. '
        "Hours, minutes and seconds are each optional but keep that order. Return None if the "
        "text is empty or not in this form.",
        function="parse_duration",
        cases=(
            (["1h30m"], 5400),
            (["2h5s"], 7205),
            (["90m"], 5400),
            ([""], None),
            (["10"], None),
            (["5m1h"], None),
            (["1h later"], None),
        ),
        good=r"""
import re

def parse_duration(text):
    found = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", text)
    if not text or not found:
        return None
    hours, minutes, seconds = (int(part or 0) for part in found.groups())
    return hours * 3600 + minutes * 60 + seconds
""",
        bad=r"""
import re

def parse_duration(text):
    size = {"h": 3600, "m": 60, "s": 1}
    found = re.findall(r"(\d+)([hms])", text)
    return sum(int(n) * size[unit] for n, unit in found) if found else None
""",
    ),
    CodeTask(
        id="top-words",
        prompt="Write top_words(text, n). Return the n most common words in lower case, most "
        "common first. Words are runs of letters. Break ties alphabetically.",
        function="top_words",
        cases=(
            (["The cat and the hat", 1], ["the"]),
            (["pear apple pear apple fig", 2], ["apple", "pear"]),
            (["Stop! Go, go; stop. Wait", 3], ["go", "stop", "wait"]),
            (["", 3], []),
        ),
        good="""
import re
from collections import Counter

def top_words(text, n):
    counts = Counter(re.findall("[a-z]+", text.lower()))
    return sorted(counts, key=lambda word: (-counts[word], word))[:n]
""",
        bad="""
import re
from collections import Counter

def top_words(text, n):
    counts = Counter(re.findall("[a-z]+", text.lower()))
    return [word for word, _ in counts.most_common(n)]
""",
    ),
    CodeTask(
        id="add-months",
        prompt='Write add_months(date, months). The date is text such as "2024-01-31" and months '
        "may be negative. If the day does not exist in the new month, use that month's last day.",
        function="add_months",
        cases=(
            (["2024-01-31", 1], "2024-02-29"),
            (["2023-01-31", 1], "2023-02-28"),
            (["2024-03-31", -1], "2024-02-29"),
            (["2023-12-15", 1], "2024-01-15"),
            (["2024-01-30", 3], "2024-04-30"),
            (["2024-01-10", -1], "2023-12-10"),
        ),
        good="""
import calendar

def add_months(date, months):
    year, month, day = map(int, date.split("-"))
    year, month = divmod(year * 12 + month - 1 + months, 12)
    day = min(day, calendar.monthrange(year, month + 1)[1])
    return f"{year:04d}-{month + 1:02d}-{day:02d}"
""",
        bad="""
def add_months(date, months):
    year, month, day = map(int, date.split("-"))
    year, month = divmod(year * 12 + month - 1 + months, 12)
    return f"{year:04d}-{month + 1:02d}-{min(day, 28):02d}"
""",
    ),
    CodeTask(
        id="split-csv",
        prompt="Write split_csv(line). Split one line of comma-separated values. A field in "
        "double quotes may contain commas, and two double quotes inside it mean one.",
        function="split_csv",
        cases=(
            (["a,b,c"], ["a", "b", "c"]),
            (['a,"b,c",d'], ["a", "b,c", "d"]),
            (['"say ""hi""",x'], ['say "hi"', "x"]),
            (["a,,"], ["a", "", ""]),
        ),
        good="""
import csv

def split_csv(line):
    return next(csv.reader([line]))
""",
        bad="""
def split_csv(line):
    fields, inside, now = [], False, ""
    for letter in line:
        if letter == '"':
            inside = not inside
        elif letter == "," and not inside:
            fields.append(now)
            now = ""
        else:
            now += letter
    return fields + [now]
""",
    ),
    CodeTask(
        id="build-order",
        prompt="Write build_order(needs). It maps each job to the jobs it needs first. Return all "
        "jobs in an order that works, always taking the alphabetically first job that is ready. "
        "Return None if no order works.",
        function="build_order",
        cases=(
            ([{"app": ["lib"], "lib": []}], ["lib", "app"]),
            ([{"c": [], "b": [], "a": ["c"]}], ["b", "c", "a"]),
            ([{"a": ["b"], "b": ["a"]}], None),
            ([{"a": [], "b": ["b"]}], None),
            ([{}], []),
        ),
        good="""
def build_order(needs):
    done = []
    while len(done) < len(needs):
        ready = [job for job in needs if job not in done and set(needs[job]) <= set(done)]
        if not ready:
            return None
        done.append(min(ready))
    return done
""",
        bad="""
def build_order(needs):
    done = []
    def visit(job, path):
        if job in done or job in path:
            return
        for need in sorted(needs[job]):
            visit(need, path + [job])
        done.append(job)
    for job in sorted(needs):
        visit(job, [])
    return done
""",
    ),
    CodeTask(
        id="recent-cache",
        prompt='Write run_cache(size, steps). Steps are ["put", key, value] or ["get", key]. '
        "Return the result of each get, or None if the key is missing. When the cache is over "
        "size, drop the key that was used least recently. Both put and get count as use.",
        function="run_cache",
        cases=(
            ([1, [["put", "a", 1], ["put", "b", 2], ["get", "a"], ["get", "b"]]], [None, 2]),
            (
                [
                    2,
                    [
                        ["put", "a", 1],
                        ["put", "b", 2],
                        ["get", "a"],
                        ["put", "c", 3],
                        ["get", "a"],
                        ["get", "b"],
                    ],
                ],
                [1, 1, None],
            ),
            (
                [
                    2,
                    [
                        ["put", "a", 1],
                        ["put", "b", 2],
                        ["put", "a", 5],
                        ["put", "c", 3],
                        ["get", "a"],
                    ],
                ],
                [5],
            ),
        ),
        good="""
def run_cache(size, steps):
    kept, results = {}, []
    for action, key, *value in steps:
        found = kept.pop(key, None)
        if action == "put":
            found = value[0]
        else:
            results.append(found)
        if found is not None:
            kept[key] = found
        if len(kept) > size:
            del kept[next(iter(kept))]
    return results
""",
        bad="""
def run_cache(size, steps):
    kept, results = {}, []
    for action, key, *value in steps:
        if action == "get":
            results.append(kept.get(key))
            continue
        kept[key] = value[0]
        if len(kept) > size:
            del kept[next(iter(kept))]
    return results
""",
    ),
    CodeTask(
        id="compare-versions",
        prompt='Write compare_versions(a, b). Versions look like "1.10.2". Return -1, 0 or 1. '
        "Missing parts count as zero.",
        function="compare_versions",
        cases=(
            (["1.2", "1.10"], -1),
            (["2.0", "1.9.9"], 1),
            (["1.0", "1"], 0),
            (["1.0.1", "1"], 1),
            (["1.02", "1.2"], 0),
        ),
        good="""
from itertools import zip_longest

def compare_versions(a, b):
    pairs = zip_longest(a.split("."), b.split("."), fillvalue="0")
    for left, right in pairs:
        if int(left) != int(right):
            return -1 if int(left) < int(right) else 1
    return 0
""",
        bad="""
def compare_versions(a, b):
    left, right = ([int(part) for part in v.split(".")] for v in (a, b))
    return (left > right) - (left < right)
""",
    ),
)
