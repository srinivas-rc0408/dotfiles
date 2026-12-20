"""Headless state, metrics and static regression tests for the widget daemon."""
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

module = runpy.run_path(str(Path(__file__).resolve().parents[1] / ".local/bin/s10-widgets"), run_name="s10_widgets")
load, save = module["load_state"], module["save_state"]
class WidgetTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data" / "layout.json"
            with patch.dict(load.__globals__, STATE=path):
                self.assertIn("clock", load()[0])
                save({"clock":{"x":0.7,"y":0.25}}, "hello", True)
                self.assertEqual(load(), ({"clock":{"x":0.7,"y":0.25}}, "hello", True))
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                path.write_text('{"widgets":{"clock":{"x":50,"y":-2},"unknown":{}}}')
                self.assertEqual(load()[0], {"clock":{"x":1.0,"y":0.0}})
                path.write_text("not-json")
                self.assertIn("clock", load()[0])
    def test_metrics(self):
        total, idle = module["cpu_snapshot"]()
        self.assertGreater(total, 0)
        self.assertLessEqual(idle, total)
        self.assertGreaterEqual(module["memory"](), 0)
        self.assertLessEqual(module["memory"](), 1)
    def test_catalog(self):
        self.assertEqual(len(module["CATALOG"]), 8)
        self.assertEqual(module["clamp"](-1), 0)
        self.assertEqual(module["clamp"](9), 1)

if __name__ == "__main__":
    unittest.main()
