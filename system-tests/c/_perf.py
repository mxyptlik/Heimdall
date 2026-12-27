"""Sending load and measuring the server, for speed.py, growth.py and load.py."""

import asyncio
import json
import os
import shutil
import time
from pathlib import Path

import httpx

from lib.harness import Suite

OUT = os.environ.get("PERF_OUT", "")
FREE_BYTES = 5 * 1024**3
"""Nothing here goes on with less than this free, so a test cannot fill the disk."""


def record(case: str, **found) -> None:
    line = f"  {case} " + " ".join(f"{k}={v}" for k, v in found.items())
    print(line, flush=True)
    if OUT:
        with open(OUT, "a") as out:
            out.write(json.dumps({"case": case, **found}) + "\n")


def room(folder: Path) -> None:
    free = shutil.disk_usage(folder).free
    assert free > FREE_BYTES, f"only {free // 1024**2} MB free; stopping"


def processes(root: int) -> list[int]:
    """The server and its worker processes."""
    parents = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                parents[int(entry.name)] = int((entry / "stat").read_text().rsplit(")")[1].split()[1])
            except OSError:
                pass
    found = [root]
    for pid in found:
        found += [child for child, parent in parents.items() if parent == pid]
    return found


def cpu_seconds(root: int) -> float:
    total = 0
    for pid in processes(root):
        try:
            fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")")[1].split()
        except OSError:
            continue
        total += int(fields[11]) + int(fields[12])
    return total / os.sysconf("SC_CLK_TCK")


def resident_mb(root: int) -> float:
    total = 0
    for pid in processes(root):
        try:
            total += int(Path(f"/proc/{pid}/statm").read_text().split()[1])
        except OSError:
            continue
    return round(total * os.sysconf("SC_PAGE_SIZE") / 1024**2, 1)


def client(server) -> httpx.AsyncClient:
    limits = httpx.Limits(max_connections=2000, max_keepalive_connections=500, keepalive_expiry=1)
    return httpx.AsyncClient(base_url=server.url, timeout=60, limits=limits)


class Load:
    def __init__(self) -> None:
        self.took: list[float] = []
        self.codes: dict[str, int] = {}
        self.whole = 0.0

    def p(self, share: float) -> float:
        took = sorted(self.took)
        return round(took[min(len(took) - 1, int(len(took) * share))] * 1000, 1) if took else 0.0

    @property
    def rate(self) -> float:
        return round(len(self.took) / self.whole, 1) if self.whole else 0.0


async def load(
    t, http, keys: list[str], body: dict, at_once: int, total: int = 0, seconds: float = 0
) -> Load:
    """`total` requests, or as many as fit in `seconds`, `at_once` at a time."""
    result = Load()
    sent = 0
    end = time.monotonic() + seconds

    async def one() -> None:
        nonlocal sent
        while (sent < total) if total else (time.monotonic() < end):
            n = sent
            sent += 1
            if n % 500 == 0:
                room(t.folder)
                t.standin.calls.clear()  # or a long run keeps every body in memory
                t.standin.seen.clear()
            headers = {"Authorization": f"Bearer {keys[n % len(keys)]}"}
            began = time.perf_counter()
            try:
                reply = await http.post("/v1/chat/completions", json=body, headers=headers)
                code = str(reply.status_code)
                if reply.status_code >= 400:
                    code += " " + str(reply.json().get("error", {}).get("code", ""))
            except httpx.HTTPError as exc:
                code = type(exc).__name__
            result.took.append(time.perf_counter() - began)
            result.codes[code] = result.codes.get(code, 0) + 1

    began = time.monotonic()
    await asyncio.gather(*(one() for _ in range(at_once)))
    result.whole = time.monotonic() - began
    return result


async def teams(t, server, count: int, cap: str = "1000"):
    limits = {"requests_per_minute": 100000, "concurrent_requests": 1000}
    return [await t.workspace(server, cap=cap, **limits) for _ in range(count)]


__all__ = ["Load", "Suite", "client", "cpu_seconds", "load", "record", "resident_mb", "room", "teams"]
