import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path

from ghoststar import Ghoststar, Divergence, RecordedFailure


class ReplayIntegrityTests(unittest.TestCase):
    key = bytes(range(32))

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "trace.jsonl"

    def record(self, key):
        with Ghoststar(self.path, "record", integrity_key=key) as box:
            box.call("lookup", {}, lambda: {"ok": True})

    def test_digest_wire_format(self):
        self.record(self.key)
        header, call, end = self.path.read_bytes().splitlines(keepends=True)
        signed = b'AgentBlackBox schema 2\x00' + header + call + b'{"count":1,"type":"end"}'
        expected = hmac.new(self.key, signed, hashlib.sha256).hexdigest()
        self.assertEqual(json.loads(end)["hmac_sha256"], expected)
        with Ghoststar(self.path, "replay", integrity_key=self.key) as box:
            self.assertEqual(box.call("lookup", {}), {"ok": True})

    def test_rejects_wrong_or_missing_key(self):
        self.record(self.key)
        for key in (bytes(32), None):
            with self.subTest(key=key), self.assertRaises(Divergence):
                Ghoststar(self.path, "replay", integrity_key=key)

    def test_rejects_unsigned_before_agent_runs(self):
        self.record(None)
        with self.assertRaises(Divergence):
            Ghoststar(self.path, "replay", integrity_key=self.key)

    def test_rejects_tampering_truncation_and_trailing_data(self):
        self.record(self.key)
        original = self.path.read_bytes()
        for data in (original.replace(b'true', b'false'),
                     original.replace(b'"seq":0', b'"seq": 0'),
                     original.replace(b'"count":1', b'"count":0'),
                     original.splitlines(keepends=True)[0],
                     original + b'{}\n'):
            with self.subTest(data=data), self.assertRaises(Divergence):
                self.path.write_bytes(data)
                Ghoststar(self.path, "replay", integrity_key=self.key)

    def test_size_limit_is_inclusive(self):
        self.record(None)
        size = self.path.stat().st_size
        with Ghoststar(self.path, "replay", max_trace_bytes=size) as box:
            box.call("lookup", {})
        with self.assertRaises(Divergence):
            Ghoststar(self.path, "replay", max_trace_bytes=size - 1)

    def test_weak_key_rejected_before_file_creation(self):
        with self.assertRaises(ValueError):
            Ghoststar(self.path, "record", integrity_key=b"short")
        self.assertFalse(self.path.exists())

    def test_reentry_cannot_finalize_partial_trace(self):
        with self.assertRaises(Divergence):
            with Ghoststar(self.path, "record") as box:
                with self.assertRaises(RuntimeError), box:
                    pass
        with self.assertRaises(Divergence):
            Ghoststar(self.path, "replay")

    def test_reentrant_close_cannot_finalize_partial_trace(self):
        with self.assertRaises(RuntimeError), Ghoststar(self.path, "record") as box:
            box.call("close", {}, lambda: box.__exit__(None, None, None))
        with self.assertRaises(Divergence):
            Ghoststar(self.path, "replay")

    def test_substitute_output_on_error_without_live_execution(self):
        def fail():
            raise TimeoutError()
        with Ghoststar(self.path, "record", integrity_key=self.key) as box:
            with self.assertRaises(RecordedFailure):
                box.call("lookup", {}, fail)
        faults = [{"seq": 0, "output": None}]
        with Ghoststar(self.path, "replay", integrity_key=self.key, faults=faults) as box:
            self.assertIsNone(box.call("lookup", {}, self.fail))

    def test_faults_apply_only_after_boundary_match(self):
        self.record(None)
        faults = [{"seq": 0, "output": 99}]
        with self.assertRaises(Divergence), Ghoststar(self.path, "replay", faults=faults) as box:
            box.call("different", {})

    def test_invalid_fault_combinations(self):
        self.record(None)
        for faults in ([{"seq": 0, "output": 0, "error": "err"}],
                       [{"seq": 0, "output": 0}, {"seq": 0, "error": "err"}],
                       [{"seq": True, "output": 0}], {}):
            with self.subTest(faults=faults), self.assertRaises(ValueError):
                Ghoststar(self.path, "replay", faults=faults)
