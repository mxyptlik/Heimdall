"""Execute the actual public examples through the real SDK with a local fake transport."""
import io
import json
import os
import runpy
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[3]

class Response(io.BytesIO):
    status = 200
    def __init__(self, status, finish="completed"):
        super().__init__(json.dumps({"status": status, "candidateId": "example", "events": [{"kind": "text", "delta": "hello"}, {"kind": "finish", "reason": finish}], "attemptsUsed": 1}).encode())
    def getcode(self):
        return self.status

class PublicExamples(unittest.TestCase):
    def test_sync_and_async_success_and_interruption(self):
        for name in ("python-first-request.py", "python-async-request.py"):
            for status in ("completed", "interrupted"):
                with self.subTest(name=name, status=status), patch.dict(os.environ, {"HEIMDALL_BASE_URL": "https://gateway.example.test", "HEIMDALL_API_KEY": "disposable", "HEIMDALL_POLICY_REF": "policy-example"}), patch("urllib.request.urlopen", side_effect=lambda *args, **kwargs: Response(status)) as transport, redirect_stdout(io.StringIO()) as output:
                    runpy.run_path(str(ROOT / "content" / "examples" / name))
                    self.assertIn(status, output.getvalue())
                    body = json.loads(transport.call_args.args[0].data)
                    self.assertEqual(body["routeRequest"]["policyRef"], "policy-example")
    def test_direct_error_fields(self):
        for name in ("python-first-request.py", "python-async-request.py"):
            error = HTTPError("https://gateway.example.test", 403, "refused", {}, io.BytesIO(b'{"error":{"code":"POLICY_DENIED","message":"test refusal","retryable":false}}'))
            with self.subTest(name=name), patch.dict(os.environ, {"HEIMDALL_BASE_URL": "https://gateway.example.test", "HEIMDALL_API_KEY": "disposable", "HEIMDALL_POLICY_REF": "policy-example"}), patch("urllib.request.urlopen", side_effect=error), self.assertRaisesRegex(RuntimeError, "POLICY_DENIED: test refusal"):
                runpy.run_path(str(ROOT / "content" / "examples" / name))
    def test_truncated_output_is_not_reported_as_complete(self):
        for name in ("python-first-request.py", "python-async-request.py"):
            with self.subTest(name=name), patch.dict(os.environ, {"HEIMDALL_BASE_URL": "https://gateway.example.test", "HEIMDALL_API_KEY": "disposable", "HEIMDALL_POLICY_REF": "policy-example"}), patch("urllib.request.urlopen", side_effect=lambda *args, **kwargs: Response("completed", "length")), redirect_stdout(io.StringIO()) as output:
                runpy.run_path(str(ROOT / "content" / "examples" / name))
                self.assertIn("truncated", output.getvalue())

if __name__ == "__main__":
    unittest.main()
