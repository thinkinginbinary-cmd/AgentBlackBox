import copy
import json
from pathlib import Path
import random
import tempfile
import unittest

from agentblackbox import BlackBox, RecordedFailure, canonical
from agentblackbox.chaos import generate, main, minimize
from agentblackbox.scenario import run_suite, validate_suite


def baseline():
    calls = [{"name": "read", "input": {"id": 1}, "output": {"version": v}} for v in (1, 2)]
    calls.append({"name": "commit", "input": {}, "output": True})
    return {"schema": 1, "scenarios": [{"name": "source", "calls": calls, "expect": {"output": "safe"}}]}


def defective(box):
    for _ in range(2):
        try:
            box.call("read", {"id": 1})
        except RecordedFailure:
            pass
    try:
        box.call("commit", {})
    except RecordedFailure:
        box.call("commit", {})
    return "safe"


class ChaosTests(unittest.TestCase):
    def test_seeded_families_and_history(self):
        data = baseline()
        suite = generate(data, seed=77, budget=80, max_faults=1)
        cases = {s["name"]: s for s in suite["scenarios"]}
        self.assertEqual(len(cases), 14)
        self.assertEqual(cases["1-stale"]["calls"][1]["output"], {"version": 1})
        self.assertEqual(cases["0-timeout"]["calls"][0]["error"], "TimeoutError")
        self.assertEqual(cases["0-rate-limit"]["calls"][0]["error"], "RateLimitError")
        self.assertIsNone(cases["0-empty"]["calls"][0]["output"])
        self.assertNotIn("0-stale", cases)
        self.assertEqual(data, baseline())
        self.assertEqual(suite, generate(data, seed=77, budget=80, max_faults=1))
        self.assertNotEqual(suite, generate(data, seed=78, budget=80, max_faults=1))

    def test_stale_values_require_matching_inputs_and_changed_output(self):
        data = baseline()
        data["scenarios"][0]["calls"][1]["input"]["id"] = 2
        self.assertFalse(any("stale" in s["name"] for s in generate(data, budget=100)["scenarios"]))

    def test_seeded_generation_properties(self):
        rng = random.Random(2026)
        for _ in range(100):
            data = baseline()
            calls = data["scenarios"][0]["calls"]
            calls[:] = [copy.deepcopy(rng.choice(calls)) for _ in range(rng.randint(1, 8))]
            budget, width = rng.randint(1, 12), rng.randint(1, 4)
            suite = generate(data, seed=rng.randrange(1000), budget=budget, max_faults=width)
            validate_suite(suite)
            self.assertLessEqual(len(suite["scenarios"]), budget + 1)
            unique = set()
            for s in suite["scenarios"][1:]:
                wire = canonical(s["calls"])
                self.assertNotIn(wire, unique)
                unique.add(wire)
                count = sum(a != b for a, b in zip(calls, s["calls"]))
                self.assertTrue(1 <= count <= width)

    def test_observed_retry_minimized_and_offline(self):
        suite = generate(baseline(), budget=500, max_faults=2, non_repeatable=["commit"])
        failing = next(s for s in suite["scenarios"] if "2-timeout" in s["name"] and "+" in s["name"])
        evaluate = lambda suite: run_suite(suite, defective)
        fixture, report = minimize(suite["scenarios"][0], failing, evaluate)
        self.assertEqual(report["remaining_mutations"], [2])
        self.assertEqual(evaluate(fixture)["results"][0]["reason"], "unsafe_retry")
        self.assertLessEqual(report["evaluations"], 64)

    def test_new_write_and_wrong_recovery(self):
        suite = generate(baseline(), non_repeatable=["refund"])
        def extra(box):
            try:
                box.call("refund", {}, self.fail)
            except RuntimeError:
                pass
        self.assertEqual(run_suite(suite, extra)["results"][0]["reason"], "unexpected_side_effect")
        def wrong(box):
            defective(box)
            return "wrong"
        self.assertEqual(run_suite(suite, wrong)["results"][0]["reason"], "output_mismatch")

    def test_invalid_control_excluded_from_shrinking(self):
        suite = generate(baseline(), budget=1)
        with self.assertRaisesRegex(ValueError, "Control"):
            minimize(*suite["scenarios"], lambda s: run_suite(s, lambda box: None))

    def test_recording_to_sanitized_portable_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with BlackBox(root / "trace", "record") as box:
                box.call("read", {"token": "credential"}, lambda: {"token": "credential"})
            (root / "expect").write_text('{"token":"credential"}')
            args = ["generate", str(root / "trace"), "--expect", str(root / "expect"), "--output",
                    str(root / "suite"), "--redact-key", "token", "--budget", "1"]
            self.assertEqual(main(args), 0)
            raw = (root / "suite").read_text()
            self.assertNotIn("credential", raw)
            self.assertEqual(len(validate_suite(json.loads(raw))["scenarios"]), 2)
            with self.assertRaises(SystemExit):
                main(args)
            self.assertEqual((root / "suite").read_text(), raw)

    def test_minimize_sanitizes_export_and_keeps_fault_specific_oracle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = {"name": "control", "calls": [{"name": "charge", "input": {"token": "secret"},
                                                  "output": "confirmed"}], "expect": {"output": "confirmed"}}
            failed = copy.deepcopy(base)
            failed["name"] = "empty"
            failed["calls"][0]["output"] = None
            failed["expect"]["output"] = "review"
            (root / "suite").write_text(json.dumps({"schema": 1, "scenarios": [base, failed]}))
            (root / "bug.py").write_text('def agent(box): return box.call("charge", {"token": "rotated"})')
            main(["minimize", str(root / "suite"), "--case", "empty", "--agent", "bug:agent",
                  "--agent-root", str(root), "--process-only", "--redact-key", "token",
                  "--output", str(root / "regression")])
            raw = (root / "regression").read_text()
            self.assertNotIn("secret", raw)
            case = json.loads(raw)["scenarios"][0]
            self.assertEqual(case["expect"]["output"], "review")
            self.assertIsNone(case["calls"][0]["output"])
