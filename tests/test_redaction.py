import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from ghoststar import Ghoststar, Divergence, PolicyViolation, RecordedFailure
from ghoststar.asyncio import AsyncGhoststar
from ghoststar.scenario import from_recording, run_suite


class RedactionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "trace"
        self.options = {"redact_keys": ["token"], "integrity_key": bytes(range(32))}

    def test_nested_masks_before_authenticated_write(self):
        inputs = {"list": [{"ToKeN": {"nested": "credential-A"}}], "id": 1}
        result = {"TOKEN": "credential-B", "id": 2}
        seen = []
        def allow(name, payload):
            seen.append(payload)
            return True
        with Ghoststar(self.path, "record", policy=allow, **self.options) as box:
            self.assertEqual(box.call("read", inputs, lambda: result), result)
        self.assertEqual(seen, [inputs])
        self.assertEqual(inputs["list"][0]["ToKeN"]["nested"], "credential-A")
        self.assertNotIn(b"credential", self.path.read_bytes())
        inputs["list"][0]["ToKeN"] = "rotated"
        with Ghoststar(self.path, "replay", **self.options) as box:
            self.assertEqual(box.call("read", inputs, self.fail), {"TOKEN": "[REDACTED]", "id": 2})
        with self.assertRaises(Divergence), Ghoststar(self.path, "replay", **self.options) as box:
            box.call("read", dict(inputs, id=9))

    def test_policy_sees_unmasked_credentials_on_replay(self):
        with Ghoststar(self.path, "record", **self.options) as box:
            box.call("read", {"token": "real"}, lambda: True)
        with self.assertRaises(PolicyViolation):
            with Ghoststar(self.path, "replay", policy=lambda n, p: p["token"] == "real", **self.options) as box:
                box.call("read", {"token": "wrong"})

    def test_export_legacy_trace_and_expected_output(self):
        with Ghoststar(self.path, "record") as box:
            box.call("read", {"token": "credential-in"}, lambda: {"token": "credential-out"})
        suite = from_recording(self.path, name="export", expected_output={"token": "credential-expected"},
                               redact_keys=["token"])
        self.assertNotIn("credential", json.dumps(suite))
        report = run_suite(suite, lambda box: box.call("read", {"token": "another"}), redact_keys=["token"])
        self.assertTrue(report["passed"])
        with Ghoststar(self.path, "replay", redact_keys=["token"]) as box:
            self.assertEqual(box.call("read", {"token": "another"}), {"token": "[REDACTED]"})

    def test_redacts_recorded_failure_inputs_and_fault_outputs(self):
        with Ghoststar(self.path, "record", **self.options) as box:
            with self.assertRaises(RecordedFailure):
                box.call("read", {"token": "credential"}, lambda: 1 / 0)
        self.assertNotIn("credential", self.path.read_text())
        with Ghoststar(self.path, "replay", faults=[{"seq": 0, "output": {"token": "credential"}}],
                      **self.options) as box:
            self.assertEqual(box.call("read", {"token": "new"}), {"token": "[REDACTED]"})

    def test_invalid_redaction_config_before_recording(self):
        for invalid in ("password", [""], [1]):
            with self.subTest(invalid=invalid), self.assertRaises((ValueError, TypeError)):
                Ghoststar(self.path, "record", redact_keys=invalid)
            self.assertFalse(self.path.exists())

    def test_async_record_sync_replay(self):
        async def record():
            async with AsyncGhoststar(self.path, "record", **self.options) as box:
                result = await box.call("read", {"token": "credential"}, lambda: asyncio.sleep(
                    0, result=[{"TOKEN": "credential", "id": 7}]))
                self.assertEqual(result[0]["TOKEN"], "credential")
        asyncio.run(record())
        self.assertNotIn("credential", self.path.read_text())
        with Ghoststar(self.path, "replay", **self.options) as box:
            self.assertEqual(box.call("read", {"token": "another"})[0]["TOKEN"], "[REDACTED]")
