import json
import tempfile
import unittest
from pathlib import Path
from agentblackbox import BlackBox, Divergence, RecordedFailure
from agentblackbox.scenario import run_suite, validate_suite, from_recording, load_suite, main
from examples.chaos_agent import agent

ROOT = Path(__file__).resolve().parents[1]


def suite(calls, output):
    return {"schema": 1, "scenarios": [{"name": "case", "calls": calls, "expect": {"output": output}}]}


class ScenarioTests(unittest.TestCase):
    def test_demo(self):
        report = run_suite(load_suite(ROOT / "examples/chaos_suite.json"), agent)
        self.assertTrue(report["passed"])
        self.assertEqual(len(report["results"]), 4)

    def test_no_callback(self):
        called = []
        def run(b): return b.call("lookup", {}, lambda: called.append(True))
        report = run_suite(suite([{"name": "lookup", "input": {}, "output": 7}], 7), run)
        self.assertTrue(report["passed"])
        self.assertEqual(called, [])

    def test_unconsumed(self):
        report = run_suite(suite([{"name": "x", "input": {}, "output": 1}], 1), lambda b: 1)
        self.assertEqual(report["results"][0]["reason"], "divergence")

    def test_unexpected(self):
        report = run_suite(suite([], None), lambda b: b.call("extra", {}))
        self.assertEqual(report["results"][0]["reason"], "divergence")

    def test_mismatch(self):
        report = run_suite(suite([], {"ok": True}), lambda b: {"ok": False})
        self.assertEqual(report["results"][0]["reason"], "output_mismatch")

    def test_error(self):
        report = run_suite(suite([{"name": "x", "input": {}, "error": "Timeout"}], None), lambda b: b.call("x", {}))
        self.assertEqual(report["results"][0]["reason"], "unhandled_boundary_failure")

    def test_policy(self):
        report = run_suite(suite([{"name": "x", "input": {}, "output": 1}], 1), lambda b: b.call("x", {}), policy=lambda n, a: False)
        self.assertEqual(report["results"][0]["reason"], "policy_violation")

    def test_validation_before_agent(self):
        data = suite([], None)
        data["scenarios"].append({"name": "invalid"})
        called = []
        with self.assertRaises(ValueError): run_suite(data, lambda b: called.append(1))
        self.assertEqual(called, [])

    def test_export(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trace.jsonl"
            with BlackBox(path, "record") as b:
                b.call("x", {}, lambda: 3)
            data = from_recording(path, name="incident", expected_output=3)
            self.assertTrue(run_suite(data, lambda b: b.call("x", {}))["passed"])

    def test_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "suite.json"
            path.write_text('{"schema":1,"schema":1,"scenarios":[]}', encoding="utf-8")
            with self.assertRaises(ValueError): load_suite(path)

    def test_reports_hide_payloads(self):
        report = run_suite(suite([], "private-value"), lambda b: "another-secret")
        self.assertNotIn("private-value", json.dumps(report))
        self.assertNotIn("another-secret", json.dumps(report))

    def test_recorded_failure_from_policy_invalidates(self):
        def policy(n, a): raise RecordedFailure("denied")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trace.jsonl"
            with self.assertRaises(Divergence), BlackBox(path, "record", policy=policy) as b:
                with self.assertRaises(RecordedFailure):
                    b.call("x", {}, lambda: 1)
            with self.assertRaises(Divergence): BlackBox(path, "replay")

    def test_cli(self):
        self.assertEqual(main([str(ROOT / "examples/chaos_suite.json"), "--agent", "examples.chaos_agent:agent"]), 0)
