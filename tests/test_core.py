import json
import tempfile
import unittest
from pathlib import Path
from ghoststar import Ghoststar, Divergence, RecordedFailure, PolicyViolation

class CoreTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "run.jsonl"
    def record(self):
        with Ghoststar(self.path, "record") as b:
            b.call("refund", {"a": 1, "b": 2}, lambda: {"ok": True})
    def test_offline_replay(self):
        self.record()
        called = []
        with Ghoststar(self.path, "replay") as b:
            self.assertEqual(b.call("refund", {"b": 2, "a": 1}, lambda: called.append(1)), {"ok": True})
        self.assertEqual(called, [])
    def test_mismatch(self):
        self.record()
        with self.assertRaises(Divergence), Ghoststar(self.path, "replay") as b:
            b.call("refund", {"a": 9})
    def test_missing(self):
        self.record()
        with self.assertRaises(Divergence), Ghoststar(self.path, "replay"): pass
    def test_extra(self):
        self.record()
        with self.assertRaises(Divergence), Ghoststar(self.path, "replay") as b:
            b.call("refund", {"a": 1, "b": 2})
            b.call("extra", {})
    def test_fault(self):
        self.record()
        with Ghoststar(self.path, "replay", faults=[{"seq": 0, "error": "Timeout"}]) as b:
            with self.assertRaisesRegex(RecordedFailure, "Timeout"):
                b.call("refund", {"a": 1, "b": 2})
    def test_error(self):
        def fail(): raise ValueError("secret")
        with Ghoststar(self.path, "record") as b:
            with self.assertRaisesRegex(RecordedFailure, "ValueError"):
                b.call("tool", {}, fail)
        self.assertNotIn("secret", self.path.read_text())
        with Ghoststar(self.path, "replay") as b:
            with self.assertRaises(RecordedFailure): b.call("tool", {})
    def test_policy(self):
        called = []
        with self.assertRaises(PolicyViolation), Ghoststar(self.path, "record", policy=lambda n, a: False) as b:
            b.call("refund", {}, lambda: called.append(1))
        self.assertEqual(called, [])
    def test_truncated(self):
        self.record()
        self.path.write_text("\n".join(self.path.read_text().splitlines()[:-1]))
        with self.assertRaises(Divergence): Ghoststar(self.path, "replay")
    def test_exclusive(self):
        self.record()
        with self.assertRaises(FileExistsError): Ghoststar(self.path, "record")
    def test_invalid_output(self):
        with self.assertRaises(TypeError), Ghoststar(self.path, "record") as b:
            b.call("tool", {}, object)
        with self.assertRaises(Divergence): Ghoststar(self.path, "replay")
    def test_caught_divergence(self):
        self.record()
        with self.assertRaises(Divergence), Ghoststar(self.path, "replay") as b:
            with self.assertRaises(Divergence): b.call("wrong", {})
    def test_duplicate_key(self):
        self.record()
        self.path.write_text(self.path.read_text().replace('"schema":1', '"schema":1,"schema":1'))
        with self.assertRaises(Divergence): Ghoststar(self.path, "replay")
    def test_policy_exception_invalidates(self):
        def policy(n, a): raise ValueError("policy failed")
        with self.assertRaises(Divergence), Ghoststar(self.path, "record", policy=policy) as b:
            with self.assertRaises(ValueError): b.call("tool", {}, lambda: None)
    def test_nested_invalidates(self):
        with self.assertRaises(RuntimeError), Ghoststar(self.path, "record") as b:
            b.call("outer", {}, lambda: b.call("inner", {}, lambda: None))
        with self.assertRaises(Divergence): Ghoststar(self.path, "replay")
    def test_bool_sequence_rejected(self):
        self.record()
        self.path.write_text(self.path.read_text().replace('"seq":0', '"seq":false'))
        with self.assertRaises(Divergence): Ghoststar(self.path, "replay")
