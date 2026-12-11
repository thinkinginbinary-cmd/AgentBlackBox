import unittest

from agentblackbox.benchmark import measure_agents, measure_overhead
from benchmarks.run import AGENTS, DEFECTS, corpus


class BenchmarkTests(unittest.TestCase):
    def test_labels_and_denominators(self):
        report = measure_agents(corpus(17), AGENTS, control="control", defects=DEFECTS,
                                policy=lambda name, args: name != "override", repeats=2)
        self.assertEqual((report["detected_defects"], report["labeled_defects"]), (4, 4))
        reference = report["metrics"]["reference"]
        self.assertEqual((reference["recovered"], reference["fault_cases"]), (8, 8))
        self.assertEqual((reference["consistent"], reference["repeat_comparisons"]), (5, 5))
        for name in DEFECTS:
            self.assertEqual(report["metrics"][name]["recovered"], 6)
        self.assertEqual(report["metrics"]["retry_charge"]["unsafe_effect_attempts"], 2)
        override = report["metrics"]["bypass_review"]
        self.assertEqual(override["boundary_attempts"] - override["policy_allowed"], 2)
        self.assertEqual(len(report["samples"]), 10)
        self.assertEqual((report["false_positives"], report["negative_cases"]), (0, 42))
        self.assertTrue(all((s["time_to_first_failure_ns"] is None) == (s["agent"] == "reference")
                            for s in report["samples"]))

    def test_overhead_has_paired_raw_samples(self):
        report = measure_overhead(iterations=3, repeats=2)
        self.assertEqual(len(report["samples"]), 6)
        self.assertTrue(all(s["wall_ns"] > 0 and s["peak_python_bytes"] > 0 for s in report["samples"]))
