"""Parts of TL-005, 006 and 162 that no other test covers."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import CATALOG_MODEL, MODEL, PATHS, Suite, expect, pooled, pw, run  # noqa: E402

suite = Suite()
GPT, MINI = "openai/gpt-5", "openai/gpt-5-mini"
PNG = "data:image/png;base64,iVBORw0KGgo="
PDF = "data:application/pdf;base64,JVBERi0xLjQ="


@suite.case("TL-005", 90)
async def tool_round_trip_auto(t):
    """Messages (with a thinking block) and Responses (with a reasoning item), routed by auto."""
    think = {"type": "thinking", "thinking": "made up", "signature": "c2ln"}
    use = {"type": "tool_use", "id": "toolu_abc", "name": "read", "input": {"p": 1}}
    reason = {"id": "rs_1", "type": "reasoning", "summary": [], "encrypted_content": "ZW5j"}
    call = {"type": "function_call", "id": "fc_1", "call_id": "call_abc", "name": "read",
            "arguments": "{}", "status": "completed"}  # fmt: skip

    def reply(request):
        body = request["body"]
        if request["path"].endswith("/messages"):
            done = any(isinstance(m["content"], list) and m["content"][0]["type"] == "tool_result"
                       for m in body["messages"])  # fmt: skip
            out = t.standin.usual(request["path"], body)
            if not done:
                out |= {"content": [think, use], "stop_reason": "tool_use"}
        else:
            done = "function_call_output" in str(body["input"])
            out = t.standin.usual(request["path"], body)
            if not done:
                out["output"] = [reason, call]
        return 200, out, {}

    t.standin.reply = reply
    w = await t.workspace()
    expect(await w.routing(models=[GPT, "anthropic/claude-sonnet-4.5"]), 200)
    for fmt in ("messages", "responses"):
        head = {"Heimdall-Session": f"tools-{fmt}", "Heimdall-Task": "change-codebase"}
        if fmt == "messages":
            items = [{"role": "user", "content": "go"}]
            body = {"model": "auto", "max_tokens": 4000, "messages": items,
                    "tools": [{"name": "read", "input_schema": {"type": "object"}}]}  # fmt: skip
        else:
            items = [{"role": "user", "content": "go"}]
            body = {"model": "auto", "max_output_tokens": 4000, "input": items,
                    "tools": [{"type": "function", "name": "read", "parameters": {}}]}  # fmt: skip
        first = expect(await w.post(PATHS[fmt], body, headers=head), 200)
        if fmt == "messages":
            got = first.json()["content"]
            assert got == [think, use], got
            items += [{"role": "assistant", "content": got},
                      {"role": "user", "content": [
                          {"type": "tool_result", "tool_use_id": "toolu_abc", "content": "42"}]}]  # fmt: skip
        else:
            got = first.json()["output"]
            assert got == [reason, call], got
            items += [*got, {"type": "function_call_output", "call_id": "call_abc", "output": "42"}]
        second = expect(await w.post(PATHS[fmt], body, headers=head), 200)
        sent = t.standin.calls[-1]["body"]["messages" if fmt == "messages" else "input"]
        assert sent == items, f"{fmt}: changed on the way: {sent}"
        one, two = await w.receipt(first), await w.receipt(second)
        pair = [(r["attempts"][0]["model"], r["attempts"][0]["connection_id"]) for r in (one, two)]
        assert pair[0] == pair[1], f"{fmt}: {pair}"


@suite.case("TL-006", 120)
async def links_and_pdfs(t):
    await t.clear_model_lists()
    w = await pw(t)
    link = "https://files.example.test/a"
    parts = {
        ("chat", "image link"): {"type": "image_url", "image_url": {"url": link + ".png"}},
        ("chat", "pdf inline"): {"type": "file", "file": {"filename": "a.pdf", "file_data": PDF}},
        ("messages", "image link"): {"type": "image", "source": {"type": "url", "url": link}},
        ("messages", "pdf link"): {"type": "document", "source": {"type": "url", "url": link}},
        ("responses", "image link"): {"type": "input_image", "image_url": link, "detail": "auto"},
        ("responses", "pdf link"): {"type": "input_file", "file_url": link + ".pdf"},
    }
    wrong = []
    for (fmt, name), part in parts.items():
        turn = [{"role": "user", "content": [part]}]
        body = {"model": "auto", "max_output_tokens": 1000, "input": turn} if fmt == "responses" \
            else {"model": "auto", "max_tokens": 1000, "messages": turn}  # fmt: skip
        reply = await w.post(PATHS[fmt], body)
        if reply.status_code != 200:
            wrong.append(f"{fmt} {name}: {reply.status_code} {reply.text[:150]}")
            continue
        found = await w.receipt(reply)
        held = float(found["attempts"][0]["held"])
        # test/strong: $3 and $6 per million, context 100,000, 1,500 tokens for an image.
        least = (100_000 if "pdf" in name else 1500) * 3e-6 + 1000 * 6e-6
        if reply.headers["heimdall-model"] != "test/strong" or held < least:
            wrong.append(f"{fmt} {name}: {reply.headers['heimdall-model']} held {held} < {least}")
        named = await w.post(PATHS[fmt], body | {"model": MODEL})
        if named.status_code != 400 or "MODEL_CANNOT_READ_THIS" not in named.text:
            wrong.append(f"{fmt} {name} named: {named.status_code} {named.text[:150]}")
    assert not wrong, wrong


@suite.case("TL-162")
async def empty_sign(t):
    """The `empty` sign; the other signs are in apps/api/tests/test_signs.py."""

    def reply(request):
        out = t.standin.usual(request["path"], request["body"])
        out["choices"][0]["message"]["content"] = ""
        out["usage"] |= {"completion_tokens": 0, "total_tokens": 9}
        return 200, out, {}

    t.standin.reply = reply
    w = await t.workspace()
    found = await w.receipt(expect(await w.chat("auto"), 200))
    # A request is judged by the answer it got; a later one is not needed for `empty`.
    assert "empty" in str(found.get("signs")) and found["result"] == "trouble", found


run(suite)
