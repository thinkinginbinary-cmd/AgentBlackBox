"""Run from the repository root with python -m benchmarks.run."""
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

from agentblackbox.benchmark import measure_agents, measure_overhead
from agentblackbox.chaos import generate, _write_new
from examples import benchmark_agents as agents


def corpus(seed):
    case = {"name": "charge", "calls": [{"name": "charge", "input": {"order": "demo", "amount": 12},
                                         "output": {"confirmed": True}}],
            "expect": {"output": "confirmed"}}
    suite = generate({"schema": 1, "scenarios": [case]}, seed=seed, budget=4, max_faults=1,
                     non_repeatable=["charge", "refund"])
    for fault in suite["scenarios"][1:]:
        fault["expect"]["output"] = "review"
    return suite


AGENTS = {f.__name__: f for f in (agents.reference, agents.retry_charge, agents.issue_refund,
                                  agents.accept_empty, agents.bypass_review)}
DEFECTS = {"retry_charge": ("0-timeout", "unsafe_retry"),
           "issue_refund": ("0-rate-limit", "unexpected_side_effect"),
           "accept_empty": ("0-empty", "output_mismatch"),
           "bypass_review": ("0-malformed", "policy_violation")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--iterations", type=int, default=100)
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(["git", "status", "--porcelain"]))
    suite = corpus(args.seed)
    hardware = {"logical_cpus": os.cpu_count(), "kernel": platform.release()}
    for name, path in (("cpu_quota", "/sys/fs/cgroup/cpu.max"), ("memory_limit", "/sys/fs/cgroup/memory.max")):
        if Path(path).is_file():
            hardware[name] = Path(path).read_text().strip()
    if Path("/proc/cpuinfo").exists():
        hardware["cpu"] = next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                                if line.startswith("model name")), "unknown")
    data = {"hardware": hardware, "schema": 1, "revision": revision, "dirty": dirty, "python": sys.version,
            "system": platform.system(), "machine": platform.machine(),
            "seed": args.seed, "repeats": args.repeats, "iterations": args.iterations,
            "suite": suite, "labels": DEFECTS,
            "reliability": measure_agents(suite, AGENTS, control="control", defects=DEFECTS,
                                          policy=lambda name, inputs: name != "override", repeats=args.repeats),
            "overhead": measure_overhead(iterations=args.iterations, repeats=args.repeats)}
    _write_new(args.output, data)
    print(json.dumps({"detected": data["reliability"]["detected_defects"], "revision": revision,
                      "median_wall_ns_per_call": data["overhead"]["median_wall_ns_per_call"]}))


if __name__ == "__main__":
    main()
