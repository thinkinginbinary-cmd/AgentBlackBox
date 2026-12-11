"""Portable, data-only scenario contracts with strict, callback-free boundary replay."""
import argparse
import importlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import BlackBox, Divergence, PolicyViolation, RecordedFailure, canonical, snapshot, _unique


def validate_suite(suite):
    """Validate and detach all fixtures before running any trusted agent code."""
    suite = snapshot(suite)
    if type(suite) is not dict or set(suite) != {"schema", "scenarios"} or type(suite["schema"]) is not int or suite["schema"] != 1:
        raise ValueError("Invalid suite schema")
    if type(suite["scenarios"]) is not list or not suite["scenarios"]:
        raise ValueError("Suite must contain scenarios")
    names = set()
    for s in suite["scenarios"]:
        if type(s) is not dict or set(s) != {"name", "calls", "expect"}:
            raise ValueError("Invalid scenario fields")
        name = s["name"]
        if type(name) is not str or not name.strip() or name in names:
            raise ValueError("Missing or duplicate scenario name")
        names.add(name)
        if type(s["calls"]) is not list:
            raise ValueError("Calls must be a list")
        for c in s["calls"]:
            if type(c) is not dict or type(c.get("name")) is not str or not c["name"]:
                raise ValueError("Invalid call name")
            if set(c) not in ({"name", "input", "output"}, {"name", "input", "error"}):
                raise ValueError("Call requires exactly one output or error")
            if "error" in c and (type(c["error"]) is not str or not c["error"]):
                raise ValueError("Invalid call error")
        e = s["expect"]
        if type(e) is not dict or set(e) != {"output"}:
            raise ValueError("Expected output is required")
    return suite


def _write_fixture(path, calls):
    records = [{"schema": 1, "type": "header"}]
    for i, c in enumerate(calls):
        records.append(dict(c, type="call", seq=i, status="error" if "error" in c else "ok"))
    records.append({"type": "end", "count": len(calls)})
    with path.open("x", encoding="utf-8") as f:
        for event in records:
            f.write(canonical(event) + "\n")


def from_recording(path, *, name, expected_output):
    """Generate an editable single-scenario suite from a complete recording."""
    box = BlackBox(path, "replay")
    calls = [{k: snapshot(v) for k, v in e.items() if k in {"name", "input", "output", "error"}} for e in box.events]
    return validate_suite({"schema": 1, "scenarios": [{"name": name, "calls": calls, "expect": {"output": expected_output}}]})


def run_suite(suite, agent, *, policy=None):
    """Run trusted agent(box) against explicit fixtures; no live callback fallback.

    Fixture data and actual outputs are intentionally excluded from the report.
    A pass requires complete boundary consumption and canonical output equality.
    The agent and policy are arbitrary trusted Python code, not sandboxed.
    """
    suite = validate_suite(suite)
    if not callable(agent):
        raise TypeError("Agent must be callable")
    results = []
    for s in suite["scenarios"]:
        box = None
        with TemporaryDirectory(prefix="agentblackbox-") as d:
            path = Path(d) / "fixture.jsonl"
            _write_fixture(path, s["calls"])
            try:
                with BlackBox(path, "replay", policy=policy) as box:
                    output = agent(box)
                reason = "pass" if canonical(output) == canonical(s["expect"]["output"]) else "output_mismatch"
            except Divergence:
                reason = "divergence"
            except PolicyViolation:
                reason = "policy_violation"
            except RecordedFailure:
                reason = "unhandled_boundary_failure"
            except Exception:
                reason = "agent_error"
        results.append({"name": s["name"], "passed": reason == "pass", "reason": reason, "consumed": box.cursor if box else 0, "expected_calls": len(s["calls"])})
    return {"schema": 1, "passed": all(r["passed"] for r in results), "results": results}


def load_suite(path):
    with Path(path).open(encoding="utf-8") as f:
        return validate_suite(json.load(f, object_pairs_hook=_unique))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run strict offline agent reliability scenarios")
    parser.add_argument("suite")
    parser.add_argument("--agent", required=True, help="Trusted Python module:function accepting a BlackBox")
    args = parser.parse_args(argv)
    try:
        suite = load_suite(args.suite)
        module, sep, function = args.agent.partition(":")
        if not sep or not module or not function:
            raise ValueError("Use module:function")
        agent = getattr(importlib.import_module(module), function)
        report = run_suite(suite, agent)
    except Exception as exc:
        print(json.dumps({"passed": False, "error": type(exc).__name__}))
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
