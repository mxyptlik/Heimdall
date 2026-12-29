import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

from bench_real import Caps, SMALL, cleanup, model_limits, passed, run, select


class BenchTest(unittest.TestCase):
    def test_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in reversed(sorted(SMALL)):
                (root / name).mkdir()
                (root / name / "task.toml").write_text(
                    "[metadata]\nexpert_time_estimate_min=120\n[environment]\n"
                    "cpus=1\nmemory_mb=2048\nstorage_mb=10240\ngpus=0\n")
            self.assertEqual([p.name for p in select(root)[0]], [
                "regex-chess", "circuit-fibsqrt", "schemelike-metacircular-eval"])
            for field, value in (("gpus=0", "gpus=1"), ("120", "119"), ("2048", "8192")):
                file = root / "regex-chess/task.toml"
                original = file.read_text()
                file.write_text(original.replace(field, value))
                self.assertNotIn(file.parent, select(root)[0])
                file.write_text(original)

    def test_model_limits(self):
        self.assertEqual(model_limits(), dict(context=1_048_576, output=65_536))

    def test_verdict(self):
        reward = {"reward": 1}
        self.assertTrue(passed(reward, 1, []))
        for failures in ([], ["Heimdall HTTP 503"] * 11):
            self.assertFalse(passed(reward, 0, failures))
            self.assertIn("no model call succeeded", failures)
        self.assertFalse(passed(reward, 1, ["Heimdall HTTP 503"]))
        self.assertFalse(passed({"reward": 0}, 1, []))

    def test_run_errors_and_best_effort_cleanup(self):
        script = "import sys\n[print(f'err {i}', file=sys.stderr) for i in range(10)]\nsys.exit(3)\n"
        with self.assertRaises(RuntimeError) as ctx:
            run(sys.executable, "-c", script)
        message = str(ctx.exception)
        self.assertIn("-c", message)
        self.assertIn("err 9", message)
        self.assertNotIn("err 0", message)
        with contextlib.redirect_stderr(io.StringIO()) as warning:
            self.assertEqual(cleanup("remove image", sys.executable, "-c", script), "")
        self.assertIn("warning: cleanup failed (remove image)", warning.getvalue())
        self.assertIn("err 9", warning.getvalue())

    def test_caps(self):
        caps = Caps(2, 3)
        self.assertEqual([caps.take() for _ in range(3)], [True, True, False])
        caps.calls = 0
        self.assertTrue(caps.take())
        self.assertFalse(caps.take())
        caps = Caps(2, 3)
        caps.fatal = "Go HTTP 429"
        self.assertFalse(caps.take())
