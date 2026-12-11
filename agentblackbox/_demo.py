"""Reproduce an unsafe payment retry against a simulated payment service."""
import argparse
import json
from pathlib import Path

from . import BlackBox, RecordedFailure
from .chaos import _write_new, generate, minimize
from .scenario import from_recording, run_suite


def _checkout(box, *, retry, service=None):
    payment = {"order": "demo", "amount": 12}
    try:
        box.call("receipt_preferences", {"order": "demo"}, lambda: {"email": False})
    except RecordedFailure:
        pass  # Receipt preferences are optional.
    try:
        result = box.call("charge", payment, service)
    except RecordedFailure as failure:
        if retry and failure.args == ("TimeoutError",):
            box.call("charge", payment, service)
        return "review"
    return "confirmed" if result == {"confirmed": True} else "review"


def defective(box):
    return _checkout(box, retry=True)


def corrected(box):
    return _checkout(box, retry=False)


def demonstrate(folder):
    folder.mkdir(mode=0o700)
    trace = folder / "checkout.jsonl"
    charges = 0

    def charge():
        nonlocal charges
        charges += 1
        return {"confirmed": True}

    with BlackBox(trace, "record") as box:
        output = _checkout(box, retry=True, service=charge)
    base = from_recording(trace, name="control", expected_output=output)
    suite = generate(base, seed=17, budget=24, non_repeatable=["charge"])
    for case in suite["scenarios"]:
        # The demo's specification treats every abnormal charge response as ambiguous.
        if case["calls"][1].get("output") != {"confirmed": True}:
            case["expect"]["output"] = "review"
    _write_new(folder / "experiments.json", suite)
    report = run_suite(suite, defective)
    cases = {case["name"]: case for case in suite["scenarios"]}
    candidates = [cases[r["name"]] for r in report["results"] if r["reason"] == "unsafe_retry"]
    failing = max(candidates, key=lambda case: case["name"].count("+"))
    regression, reduction = minimize(cases["control"], failing, lambda fixture: run_suite(fixture, defective))
    _write_new(folder / "regression.json", regression)
    fixed = run_suite(regression, corrected)
    if charges != 1 or not fixed["passed"] or len(reduction["remaining_mutations"]) != 1:
        raise RuntimeError("Demo acceptance check failed")
    return {"simulated_charges": charges, "experiments": len(cases) - 1,
            "discovered_case": failing["name"], "finding": reduction["reason"],
            "remaining_mutations": reduction["remaining_mutations"],
            "fixed_passed": fixed["passed"]}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agentblackbox demo", description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path, help="New directory for demo artifacts")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(demonstrate(args.output_dir), indent=2))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"Demo failed: {exc}\n")
    return 0
