"""Run from apps/api with uv run --locked --no-env-file python ../../system-tests/a/bench_real.py."""
import argparse
import asyncio
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import uuid
from decimal import Decimal
from pathlib import Path

HARBOR = "f507d64c702b793ce48b08ce11ab7c95d37b5fc3"
TASKS = "2fd12b88aafdd04a52c298e3940bcb189f9766d6"
MODEL = "hy4-flash"
GO = "opencode-go"
BASE = "https://opencode.ai/inference/go/openai/v1"
# All declare 10 GiB. Screen for python:slim with at most gcc or chess added.
SMALL = {"cancel-async-tasks", "circuit-fibsqrt", "regex-chess", "schemelike-metacircular-eval"}
CLEAN = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "SYSTEMROOT") if k in os.environ}


def select(root):
    eligible, excluded = [], {}
    for path in sorted(root.glob("*/task.toml")):
        task = tomllib.loads(path.read_text(encoding="utf8"))
        env, name = task["environment"], path.parent.name
        minutes = task["metadata"].get("expert_time_estimate_min") or 0
        if minutes < 120:
            reason = "expert time below 120 min or missing"
        elif env.get("gpus") or env["memory_mb"] > 4096 or env["cpus"] > 4:
            reason = "GPU or above 4 GiB / 4 CPUs"
        elif name not in SMALL or env["storage_mb"] > 10240:
            reason = "disk fit unverified"
        else:
            eligible.append(path.parent)
            continue
        excluded.setdefault(reason, []).append(name)
    random.Random(42).shuffle(eligible)
    excluded["outside seeded three"] = [p.name for p in eligible[3:]]
    if len(eligible) < 3:
        raise ValueError("too few eligible tasks")
    return eligible[:3], excluded


class Caps:
    def __init__(self, per_task, total):
        self.limit, self.left, self.calls = per_task, total, 0
        self.fatal = self.stop = None

    def take(self):
        if self.stop or self.fatal or self.left <= 0 or self.calls >= self.limit:
            return False
        self.calls += 1
        self.left -= 1
        return True


def redact(text, *secrets):
    for secret in (os.environ.get("OPENCODE_API_KEY"), *secrets):
        if secret:
            text = text.replace(secret, "[redacted]")
    return text


def run(*args):
    cmd = [str(arg) for arg in args]
    proc = subprocess.run(cmd, env=CLEAN, text=True, capture_output=True)
    if proc.returncode:
        tail = (proc.stderr or "").strip().splitlines()[-5:]
        detail = "\n".join(tail) if tail else "(no stderr)"
        raise RuntimeError(redact(f"command failed (exit {proc.returncode}): {' '.join(cmd)}\n{detail}"))
    return proc.stdout.strip()


def cleanup(label, *args):
    try:
        return run(*args)
    except Exception as exc:
        print(f"warning: cleanup failed ({label}): {exc}", file=sys.stderr, flush=True)
        return ""


def fetch(folder, repo, rev):
    path = folder / repo
    run("git", "init", "-q", path)
    run("git", "-C", path, "fetch", "--depth=1", "https://github.com/harbor-framework/" + repo, rev)
    run("git", "-C", path, "checkout", "--detach", rev)
    return path


# The harness process only talks to localhost. The real sender gets its credential
# via stdin, never argv, Harbor, the database, or Heimdall. No redirects or retries.
SENDER = """
import json, sys, httpx
key, session, body = json.load(sys.stdin)
headers = {"authorization":"Bearer "+key,"user-agent":"heimdall","x-opencode-session":session}
with httpx.stream("POST", "https://opencode.ai/inference/go/openai/v1/chat/completions",
                  headers=headers, json=body, timeout=180, trust_env=False) as r:
    print(r.status_code, flush=True)
    for line in r.iter_lines():
        print(line.replace(key, "[redacted]"), flush=True)
"""


async def relay(test, caps, key, req, send):
    stand = test.standin
    body = req["body"] or {}
    if req["method"] == "GET":
        return await stand._send(send, 200, {"rolling": {"status": "ok", "percent": 0}})
    if (req["host"] != "opencode.ai" or req["path"] != "/inference/go/openai/v1/chat/completions"
            or body.get("model") != MODEL or req["method"] != "POST"):
        caps.fatal = "unexpected provider route"
    if not caps.take():
        caps.stop = caps.fatal or caps.stop or "call cap"
        return await stand._send(send, 429, {"error": {"message": caps.stop}})
    if not key:
        return await type(stand)._serve(stand, req, send)
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-c", SENDER, env=CLEAN, stdin=-1, stdout=-1, stderr=-3, limit=16 << 20)
    try:
        proc.stdin.write(json.dumps([key, req["headers"].get("x-opencode-session", ""), body]).encode())
        proc.stdin.close()
        status = int(await proc.stdout.readline())
        if status != 200:
            caps.stop = caps.fatal = f"Go HTTP {status}"
            return await stand._send(send, status, {"error": {"message": caps.stop}})
        mime = "text/event-stream" if body.get("stream") else "application/json"
        await stand._start(send, status, {"content-type": mime})
        async for line in proc.stdout:
            data = line.removeprefix(b"data:").strip()
            if data.startswith(b"{") and data.endswith(b"}") and json.loads(data).get("error"):
                caps.stop = caps.fatal = "Go response error"
                break
            await send({"type": "http.response.body", "body": line, "more_body": True})
        await send({"type": "http.response.body", "body": b""})
    except Exception:
        caps.stop = caps.fatal = "Go transport error"
        raise
    finally:
        if proc.returncode is None:
            proc.kill()
        await proc.wait()


def model_limits():
    path = Path(__file__).resolve().parents[2] / "apps/api/src/heimdall_api/scorecard.json"
    cards = json.loads(path.read_text(encoding="utf8"))["models"]
    limits = next(c["limits"] for c in cards if c["model_id"] == "tencent/" + MODEL)
    return dict(context=limits["context_window"], output=limits["max_output"])


def passed(rewards, successes, failures):
    if not successes:
        failures.append("no model call succeeded")
    if not rewards:
        failures.append("no verifier reward")
    elif any(v != 1 for v in rewards.values()):
        failures.append("verifier did not pass")
    return not failures


async def progress(task, caps):
    minutes = 0
    while True:
        await asyncio.sleep(60)
        minutes += 1
        print(f"{task}: {caps.calls} calls, {minutes} min", flush=True)


async def trial(h, test, task, args, caps, harbor, folder, gateway):
    from fastapi import FastAPI, Request, Response

    server = await test.start(HEIMDALL_PROVIDER_TIMEOUT_S="240")
    w = await test.workspace(server)
    await w.connect(GO)
    if GO not in test._offers:
        await test.offers(GO, {MODEL: ("0", "0")}, maker="tencent", limits=h.Limits(**model_limits()),
                          doors=(h.Door(format="chat_completions", base_url=BASE),))
    models = (await w.get("/v1/models")).raise_for_status().json()["data"]
    target = next(m["id"] for m in models if m["id"] in (MODEL, "tencent/" + MODEL, GO + "/" + MODEL))
    caps.calls, caps.stop = 0, None
    ids, failures = [], []
    app = FastAPI()
    name = "bench" + uuid.uuid4().hex[:12]
    port = h.free_port()

    route = "/" + uuid.uuid4().hex

    @app.post(route + "/v1/messages")
    async def messages(request: Request):
        body = await request.json()
        body["model"] = target
        try:
            async with h.httpx.AsyncClient(timeout=260) as client:
                reply = await client.post(server.url + "/v1/messages", json=body,
                                          headers={"Authorization": "Bearer " + w.key,
                                                   "anthropic-version": "2023-06-01"})
            if rid := reply.headers.get("heimdall-request-id"):
                ids.append(rid)
            if not reply.is_success:
                failures.append(f"Heimdall HTTP {reply.status_code}")
                if reply.status_code in (401, 402, 403, 429) and not caps.stop:
                    caps.stop = caps.fatal = failures[-1]
            return Response(reply.content, reply.status_code, media_type=reply.headers.get("content-type"))
        except Exception:
            failures.append("Heimdall transport error")
            return Response(status_code=502)

    web = h.uvicorn.Server(h.uvicorn.Config(app, host=gateway, port=port, log_level="critical"))
    serving = asyncio.create_task(web.serve())
    image = tomllib.loads((task / "task.toml").read_text())["environment"]["docker_image"]
    start = time.monotonic()
    proc = None
    heartbeat = asyncio.create_task(progress(task.name, caps))
    try:
        while not web.started:
            if serving.done():
                raise RuntimeError("gateway unavailable")
            await asyncio.sleep(.05)
        async with asyncio.timeout(args.seconds):
            if shutil.disk_usage(folder).free < 3 << 30:
                raise OSError("low disk")
            proc = await asyncio.create_subprocess_exec(
                "docker", "pull", image, env=CLEAN, stdout=-3, stderr=-3, start_new_session=True)
            if await proc.wait() or shutil.disk_usage(folder).free < 2 << 30:
                raise OSError("pull or space")
            env = dict(CLEAN, ANTHROPIC_BASE_URL=f"http://{gateway}:{port}{route}",
                       ANTHROPIC_API_KEY="bench-placeholder", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
            proc = await asyncio.create_subprocess_exec(
                harbor, "trial", "start", "--path", task, "--trial-name", name,
                "--trials-dir", folder, "--agent", "claude-code", "--model", "anthropic/" + MODEL,
                "--agent-env", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1",
                cwd=folder, env=env, stdout=-3, stderr=-3, start_new_session=True)
            while proc.returncode is None and not caps.stop:
                if shutil.disk_usage(folder).free < 512 << 20:
                    caps.stop = caps.fatal = "low disk"
                await asyncio.sleep(.1)
            if proc.returncode:
                failures.append(f"Harbor exit {proc.returncode}")
    except TimeoutError:
        caps.stop = "wall time"
    except OSError as exc:
        caps.stop = caps.fatal = f"disk, image pull or launch failure: {redact(str(exc))}"
    finally:
        if proc and proc.returncode is None:
            os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()
        caps.stop = caps.stop or "finished"
        web.should_exit = True
        await serving
        heartbeat.cancel()
        for project in (name, name + "__env"):
            label = "label=com.docker.compose.project=" + project
            for cid in cleanup("list containers", "docker", "ps", "-aq", "--filter", label).split():
                cleanup("remove container", "docker", "rm", "-fv", cid)
            for network in cleanup("list networks", "docker", "network", "ls", "-q", "--filter", label).split():
                cleanup("remove network", "docker", "network", "rm", network)
        if image in cleanup("list images", "docker", "images", "--format", "{{.Repository}}:{{.Tag}}").split():
            cleanup("remove image", "docker", "image", "rm", image)

    path = folder / name
    result = json.loads((path / "result.json").read_text()) if (path / "result.json").exists() else {}
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    transcript = args.out / (task.name + ".txt")
    for source in ("trajectory.json", "claude-code.txt"):
        file = path / "agent" / source
        if file.is_file():
            transcript.write_text(file.read_text(errors="replace").replace(w.key, "[redacted]"))
            break
    else:
        failures.append("missing transcript")
    if caps.stop != "finished":
        failures.append(caps.stop)
    await w.settled()
    attempts = []
    successes = 0
    for rid in ids:
        receipt = (await w.get("/v1/requests/" + rid)).raise_for_status().json()
        attempts.extend(receipt["attempts"])
        if receipt["error"]:
            failures.append(str(receipt["error"]))
        elif receipt["attempts"]:
            successes += 1
    await server.stop()
    fields = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
    tokens = {k: sum(a[k] or 0 for a in attempts) for k in fields}
    if len(attempts) != caps.calls:
        failures.append("receipt count mismatch")
    costs = [a["cost"] for a in attempts]
    cost = str(sum(map(Decimal, costs))) if None not in costs and len(costs) == caps.calls else None
    return dict(task=task.name, passed=passed(rewards, successes, failures),
                rewards=rewards, calls=caps.calls, tokens=tokens, cost_usd=cost, failures=failures,
                seconds=round(time.monotonic()-start, 2), transcript=transcript.name if transcript.exists() else None)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    for flag in ("list", "real", "dry-run"):
        mode.add_argument("--" + flag, action="store_true")
    parser.add_argument("--out", type=Path, default=Path("bench-results"))
    parser.add_argument("--per-task", type=int, default=60)
    parser.add_argument("--total", type=int, default=150)
    parser.add_argument("--seconds", type=int, default=3600)
    args = parser.parse_args()
    if min(args.per_task, args.total, args.seconds) < 1:
        parser.error("limits must be positive")
    key = os.environ.get("OPENCODE_API_KEY") if args.real else None
    if args.real and not key:
        parser.error("set OPENCODE_API_KEY")
    if not args.list and not os.environ.get("TEST_DATABASE_URL"):
        parser.error("set TEST_DATABASE_URL")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        tasks, excluded = select(fetch(folder, "terminal-bench-2", TASKS))
        print(*(p.name for p in tasks), sep="\n", flush=True)
        if args.list:
            return 0
        for reason, names in excluded.items():
            print(reason, ", ".join(names), flush=True)
        args.out.mkdir(parents=True, exist_ok=True)
        gateway = run("docker", "network", "inspect", "bridge", "-f", "{{(index .IPAM.Config 0).Gateway}}")
        run("uv", "venv", "--python", sys.executable, folder / "tools")
        source = fetch(folder, "harbor", HARBOR)
        run("uv", "pip", "install", "--no-cache", "--python", folder / "tools/bin/python", source)
        harbor = folder / "tools/bin/harbor"
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from lib import harness as h

        caps, rows, suite = Caps(args.per_task, args.total), [], h.Suite()

        @suite.case("bench", seconds=3 * args.seconds + 600)
        async def benchmark(test):
            test.standin.cost = None
            test.standin._serve = lambda req, send: relay(test, caps, key, req, send)
            try:
                for task in tasks[:1] if args.dry_run else tasks:
                    row = await trial(h, test, task, args, caps, harbor, folder, gateway)
                    rows.append(row)
                    (args.out / "summary.json").write_text(json.dumps(
                        dict(model=MODEL, dry_run=args.dry_run, tasks=rows), indent=2))
                    (args.out / "summary.md").write_text("# " + MODEL + (" (dry run)" if args.dry_run else "") +
                        "\n\n" + "".join("- {task} | passed {passed} | {calls} calls | ${cost_usd} | {seconds}s".format(**r)
                                           + "".join(f" | {why}" for why in dict.fromkeys(r["failures"])) + "\n"
                                           for r in rows))
                    if caps.fatal or not caps.left:
                        break
            except Exception as exc:
                raise RuntimeError(redact(f"{task.name}: {type(exc).__name__}: {exc}", key or "")) from None

            if any(not r["passed"] for r in rows):
                raise AssertionError("benchmark failed, see summary.md")

        status = asyncio.run(h._run(suite, set()))
        return status or int(bool(caps.fatal) or not rows or any(not r["passed"] for r in rows))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        sys.exit(redact(f"Benchmark setup failed: {type(exc).__name__}: {exc}"))

