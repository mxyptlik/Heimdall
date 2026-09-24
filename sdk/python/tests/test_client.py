"""T048 Python SDK tests: native protocol fixtures, parity fixtures, streaming,
typed errors, cancellation/deadline semantics, and the async facade.

Stdlib only (unittest + http.server), so the packaged client can be verified in
a fresh environment with no third-party dependencies.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from heimdall_sdk import AsyncHeimdallClient, HeimdallClient

ROOT = Path(__file__).resolve().parents[3]
PARITY = json.loads(
    (ROOT / "sdk" / "parity" / "error-mapping.v1.json").read_text(encoding="utf-8")
)
FIXTURE_DIR = ROOT / "packages" / "contracts" / "test" / "fixtures" / "invocation"

ROUTE_RESULT: dict[str, Any] = {
    "decisionId": "dec_test001",
    "candidateId": "cand_test001",
    "selectedToolIds": [],
    "rankedFallbacks": [],
    "reasonCodes": ["model_selected"],
    "dependencyVersions": {"policy": "pol_test001", "catalog": "rev_test001"},
    "routingState": {
        "stateVersion": "v1",
        "priorCandidate": "cand_test001",
        "objective": "hello",
        "parentRevision": "pr_test001",
    },
    "retention": {"retained": False, "reason": "fresh_selection"},
}


def route_request() -> dict[str, Any]:
    return {
        "applicationProfile": "coding-agent",
        "policyRef": "pol_test001",
        "messages": [{"role": "user", "content": [{"type": "text", "text": "hello"}]}],
    }


def sse_text(events: list[dict[str, Any]], malformed_before: int | None = None) -> str:
    parts: list[str] = []
    for index, event in enumerate(events):
        if malformed_before == index:
            parts.append("data: {not json\n\n")
        parts.append(f"data: {json.dumps(event)}\n\n")
    parts.append("data: [DONE]\n\n")
    return "".join(parts)


def load_contract_fixtures() -> list[dict[str, Any]]:
    fixtures = []
    for path in sorted(FIXTURE_DIR.glob("*.json")):
        fixtures.append(json.loads(path.read_text(encoding="utf-8")))
    return fixtures


class _State:
    responses: dict[str, tuple[int, Any]] = {}
    stream_body: dict[str, str] = {}
    requests: list[dict[str, Any]] = []
    delay: float = 0.0


class _Handler(BaseHTTPRequestHandler):
    def _handle(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length) if length else b""
        _State.requests.append(
            {
                "path": self.path,
                "method": self.command,
                "headers": dict(self.headers),
                "body": body,
            }
        )
        if _State.delay:
            time.sleep(_State.delay)
        if self.path in _State.stream_body:
            payload = _State.stream_body[self.path].encode("utf-8")
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionAbortedError):
                pass
            return
        status, body_obj = _State.responses.get(self.path, (200, {}))
        payload = json.dumps(body_obj).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionAbortedError):
            pass

    do_GET = _handle
    do_POST = _handle

    def log_message(self, *args: Any) -> None:  # keep test output clean
        pass


class PythonSdkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        _State.responses = {}
        _State.stream_body = {}
        _State.requests = []
        _State.delay = 0.0
        self.client = HeimdallClient(self.base_url, "test-key")

    def test_route_returns_typed_result_and_headers(self) -> None:
        _State.responses["/v1/routes"] = (200, ROUTE_RESULT)
        result = self.client.route(route_request())
        self.assertTrue(result.ok)
        assert not isinstance(result, type(None))
        self.assertEqual(result.value["candidateId"], "cand_test001")  # type: ignore[union-attr]
        recorded = _State.requests[-1]
        self.assertEqual(recorded["method"], "POST")
        self.assertEqual(recorded["headers"].get("Authorization"), "Bearer test-key")
        self.assertEqual(recorded["headers"].get("Content-Type"), "application/json")
        self.assertEqual(json.loads(recorded["body"]), route_request())

    def test_error_mapping_matches_shared_parity_fixture(self) -> None:
        for case in PARITY["cases"]:
            with self.subTest(case=case["name"]):
                _State.responses["/v1/routes"] = (case["status"], case["body"])
                result = self.client.route(route_request())
                self.assertFalse(result.ok)
                error = result  # type: ignore[assignment]
                self.assertEqual(error.code, case["expected"]["code"])
                self.assertEqual(error.message, case["expected"]["message"])
                self.assertEqual(error.retryable, case["expected"]["retryable"])
                self.assertEqual(error.status, case["expected"]["status"])
                self.assertEqual(error.certainty, PARITY["defaults"]["certainty"])

    def test_timeout_maps_to_deadline_exceeded(self) -> None:
        _State.delay = 0.4
        client = HeimdallClient(self.base_url, "test-key", default_timeout_ms=50)
        result = client.route(route_request())
        self.assertFalse(result.ok)
        self.assertEqual(result.code, "DEADLINE_EXCEEDED")  # type: ignore[union-attr]
        self.assertEqual(result.status, 504)  # type: ignore[union-attr]
        self.assertTrue(result.retryable)  # type: ignore[union-attr]

    def test_cancellation_maps_to_cancelled_without_sending(self) -> None:
        cancel = threading.Event()
        cancel.set()
        before = len(_State.requests)
        result = self.client.route(route_request(), cancel_event=cancel)
        self.assertFalse(result.ok)
        self.assertEqual(result.code, "CANCELLED")  # type: ignore[union-attr]
        self.assertEqual(result.status, 499)  # type: ignore[union-attr]
        self.assertFalse(result.retryable)  # type: ignore[union-attr]
        self.assertEqual(len(_State.requests), before)

    def test_network_failure_maps_to_provider_unavailable(self) -> None:
        # A reserved .invalid hostname never resolves, so the failure is a
        # network error rather than a connect timeout on a firewalled port.
        client = HeimdallClient(
            "http://heimdall-does-not-exist.invalid", "test-key", default_timeout_ms=5000
        )
        result = client.route(route_request())
        self.assertFalse(result.ok)
        self.assertEqual(result.code, "PROVIDER_UNAVAILABLE")  # type: ignore[union-attr]
        self.assertEqual(result.status, 502)  # type: ignore[union-attr]

    def test_streaming_parses_every_contract_fixture(self) -> None:
        fixtures = load_contract_fixtures()
        self.assertGreater(len(fixtures), 0)
        for fixture in fixtures:
            if not fixture.get("valid", True):
                continue
            with self.subTest(fixture=fixture["name"]):
                _State.stream_body["/v1/invocations"] = sse_text(fixture["events"])
                stream = self.client.invoke(route_request(), stream=True)
                chunks = list(stream)
                self.assertEqual([chunk.event for chunk in chunks], fixture["events"])
                recorded = _State.requests[-1]
                self.assertEqual(recorded["headers"].get("Accept"), "text/event-stream")

    def test_malformed_frames_are_skipped_never_guessed(self) -> None:
        events = [
            {"attempt": "att_1", "seq": 0, "kind": "text", "delta": "a"},
            {"attempt": "att_1", "seq": 1, "kind": "finish", "reason": "completed"},
        ]
        _State.stream_body["/v1/invocations"] = sse_text(events, malformed_before=1)
        chunks = list(self.client.invoke(route_request(), stream=True))
        self.assertEqual([chunk.event for chunk in chunks], events)

    def test_stream_error_response_yields_single_error_event(self) -> None:
        _State.responses["/v1/invocations"] = (
            503,
            {"error": {"code": "PROVIDER_UNAVAILABLE", "message": "down", "retryable": True}},
        )
        chunks = list(self.client.invoke(route_request(), stream=True))
        self.assertEqual(len(chunks), 1)
        event = chunks[0].event
        self.assertEqual(event["kind"], "error")
        self.assertEqual(event["error"]["code"], "PROVIDER_UNAVAILABLE")
        self.assertEqual(event["error"]["status"], 503)
        self.assertTrue(event["error"]["retryable"])

    def test_auxiliary_endpoints_send_expected_shapes(self) -> None:
        _State.responses["/v1/tools/select"] = (
            200,
            {"selected": [], "omitted": [], "schemaDigest": "sha256:x"},
        )
        selected = self.client.select_tools(catalog=[], relevance={"search": 0.8})
        self.assertTrue(selected.ok)
        self.assertEqual(
            json.loads(_State.requests[-1]["body"]),
            {"enabled": True, "catalog": [], "relevance": {"search": 0.8}},
        )

        _State.responses["/v1/outcomes"] = (200, {"eventKey": "evt_1", "isNew": True})
        outcome = self.client.record_outcome(
            event_key="evt_1",
            label="tests_passed",
            payload={"suite": "unit"},
            decision_id="dec_test001",
        )
        self.assertTrue(outcome.ok)
        self.assertEqual(
            json.loads(_State.requests[-1]["body"]),
            {
                "eventKey": "evt_1",
                "label": "tests_passed",
                "payload": {"suite": "unit"},
                "consent": False,
                "decisionId": "dec_test001",
            },
        )

        _State.responses["/v1/models"] = (200, {"tenant": "t", "revision": "r", "records": []})
        models = self.client.list_models()
        self.assertTrue(models.ok)
        self.assertEqual(_State.requests[-1]["method"], "GET")

        _State.responses["/health/ready"] = (200, {"status": "ok"})
        health = self.client.health()
        self.assertTrue(health.ok)

    def test_async_client_and_streaming(self) -> None:
        async def scenario() -> None:
            _State.responses["/v1/routes"] = (200, ROUTE_RESULT)
            client = AsyncHeimdallClient(self.base_url, "test-key")
            result = await client.route(route_request())
            self.assertTrue(result.ok)

            events = [
                {"attempt": "att_1", "seq": 0, "kind": "text", "delta": "a"},
                {"attempt": "att_1", "seq": 1, "kind": "finish", "reason": "completed"},
            ]
            _State.stream_body["/v1/invocations"] = sse_text(events)
            stream = await client.invoke(route_request(), stream=True)
            collected = []
            async for chunk in stream:
                collected.append(chunk.event)
            self.assertEqual(collected, events)

        asyncio.run(scenario())

    def test_stream_cancel_stops_iteration_cooperatively(self) -> None:
        events = [
            {"attempt": "att_1", "seq": 0, "kind": "text", "delta": "a"},
            {"attempt": "att_1", "seq": 1, "kind": "text", "delta": "b"},
        ]
        _State.stream_body["/v1/invocations"] = sse_text(events)
        cancel = threading.Event()
        stream = self.client.invoke(route_request(), stream=True, cancel_event=cancel)
        iterator = iter(stream)
        first = next(iterator)
        self.assertEqual(first.event["delta"], "a")
        cancel.set()
        remaining = list(iterator)
        self.assertEqual(remaining, [])


if __name__ == "__main__":
    unittest.main()
