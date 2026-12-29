import tempfile
import unittest
from pathlib import Path

from bench_real import Caps, SMALL, select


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

    def test_caps(self):
        caps = Caps(2, 3)
        self.assertEqual([caps.take() for _ in range(3)], [True, True, False])
        caps.calls = 0
        self.assertTrue(caps.take())
        self.assertFalse(caps.take())
        caps = Caps(2, 3)
        caps.fatal = "Go HTTP 429"
        self.assertFalse(caps.take())
