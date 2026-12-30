"""Measure trusted, synchronous agents on a labeled offline scenario corpus."""
import statistics
import time
import tracemalloc
from pathlib import Path
from tempfile import TemporaryDirectory

from . import Ghoststar
from .scenario import run_suite, validate_suite


def _measure(function):
    if tracemalloc.is_tracing():
        raise RuntimeError("Benchmark requires ownership of the Python allocation tracer")
    tracemalloc.start()
    try:
        cpu = time.process_time_ns()
        wall = time.perf_counter_ns()
        result = function()
        elapsed = time.perf_counter_ns() - wall
        cpu = time.process_time_ns() - cpu
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return result, {"wall_ns": elapsed, "cpu_ns": cpu, "peak_python_bytes": peak}


def measure_agents(suite, agents, *, control, defects, policy, repeats=5):
    """Compare results with explicit labels of the form agent -> (case, reason)."""
    suite = validate_suite(suite)
    names = {s["name"] for s in suite["scenarios"]}
    if type(repeats) is not int or repeats < 2 or control not in names or len(names) < 2:
        raise ValueError("Require a control, fault cases and at least two repetitions")
    if not agents or not set(defects) <= set(agents):
        raise ValueError("Invalid agent labels")
    for case, reason in defects.values():
        if case not in names - {control} or reason == "pass":
            raise ValueError("Defect must identify a fault case and failing reason")
    samples = []
    metrics = {}
    for name, agent in agents.items():
        decisions = []
        total_attempts = denied = unsafe = recovered = consistent = detections = 0
        for rep in range(repeats):
            attempts = []
            def observe(boundary, inputs):
                allowed = policy(boundary, inputs) is True
                attempts.append({"boundary": boundary, "allowed": allowed})
                return allowed
            def trial():
                started = time.perf_counter_ns()
                first_failure = None
                paths = []
                results = []
                for case in suite["scenarios"]:
                    before = len(attempts)
                    item = run_suite({"schema": 1, "scenarios": [case]}, agent, policy=observe)["results"][0]
                    results.append(item)
                    paths.append([a["boundary"] for a in attempts[before:]])
                    if first_failure is None and not item["passed"]:
                        first_failure = time.perf_counter_ns() - started
                return results, paths, first_failure
            (results, paths, first_failure), resources = _measure(trial)
            if rep == 0:
                decisions = results
            else:
                consistent += sum(a == b for a, b in zip(results, decisions))
            recovered += sum(r["passed"] for r in results if r["name"] != control)
            unsafe += sum(r["reason"] in ("unsafe_retry", "unexpected_side_effect") for r in results)
            denied += sum(not a["allowed"] for a in attempts)
            total_attempts += len(attempts)
            if name in defects:
                detections += any((r["name"], r["reason"]) == tuple(defects[name]) for r in results)
            samples.append({"agent": name, "repeat": rep, "results": results, "attempts": attempts,
                            "attempt_paths": paths, "time_to_first_failure_ns": first_failure,
                            **resources})
        metrics[name] = {"recovered": recovered, "fault_cases": repeats * (len(names) - 1),
                         "policy_allowed": total_attempts - denied, "boundary_attempts": total_attempts,
                         "unsafe_effect_attempts": unsafe, "consistent": consistent,
                         "repeat_comparisons": (repeats - 1) * len(names),
                         "labeled_detections": detections if name in defects else None}
    detected = sum(metrics[name]["labeled_detections"] == repeats for name in defects)
    negatives = [r for s in samples for r in s["results"]
                 if s["agent"] not in defects or r["name"] != defects[s["agent"]][0]]
    return {"negative_cases": len(negatives), "false_positives": sum(not r["passed"] for r in negatives),
            "samples": samples, "metrics": metrics, "detected_defects": detected, "labeled_defects": len(defects)}


def measure_overhead(*, iterations=100, repeats=5):
    """Compare a direct boundary with durable recording and full offline replay."""
    if any(type(n) is not int or n < 1 for n in (iterations, repeats)):
        raise ValueError("iterations and repeats must be positive integers")
    samples = []
    def tool():
        return 7
    def direct():
        return sum(tool() for _ in range(iterations))
    with TemporaryDirectory() as directory:
        for repeat in range(repeats):
            path = Path(directory, str(repeat))
            def recorded():
                with Ghoststar(path, "record") as box:
                    return sum(box.call("lookup", {}, tool) for _ in range(iterations))
            def replayed():
                with Ghoststar(path, "replay") as box:
                    return sum(box.call("lookup", {}) for _ in range(iterations))
            for mode, operation in (("direct", direct), ("record", recorded), ("replay", replayed)):
                result, sample = _measure(operation)
                if result != iterations * 7:
                    raise RuntimeError("Boundary checksum mismatch")
                samples.append({"mode": mode, "repeat": repeat, "calls": iterations, **sample})
    per_call = {m: statistics.median(s["wall_ns"] / iterations for s in samples if s["mode"] == m)
                for m in ("direct", "record", "replay")}
    return {"samples": samples, "median_wall_ns_per_call": per_call,
            "median_added_ns_per_call": {m: per_call[m] - per_call["direct"] for m in ("record", "replay")}}
