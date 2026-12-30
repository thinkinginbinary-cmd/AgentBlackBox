"""Portable, data-only scenario contracts with strict, callback-free boundary replay."""
import argparse
import asyncio
from contextlib import contextmanager
import importlib
import json
from pathlib import Path

from . import Ghoststar, Divergence, PolicyViolation, RecordedFailure, canonical, snapshot
from ._redaction import key_set, redact
from ._trace import _unique
from .asyncio import AsyncGhoststar


def validate_suite(suite):
    """Validate and detach all fixtures before running any trusted agent code."""
    suite = snapshot(suite)
    if type(suite) is not dict or set(suite) != {"schema", "scenarios"} or type(suite["schema"]) is not int or suite["schema"] != 1:
        raise ValueError("Invalid suite schema")
    if type(suite["scenarios"]) is not list or not suite["scenarios"]:
        raise ValueError("Suite must contain scenarios")
    names = set()
    for s in suite["scenarios"]:
        if type(s) is not dict or set(s) - {"non_repeatable"} != {"name", "calls", "expect"}:
            raise ValueError("Invalid scenario fields")
        effects = s.get("non_repeatable", [])
        if (type(effects) is not list or any(type(n) is not str or not n for n in effects)
                or len(effects) != len(set(effects))):
            raise ValueError("non_repeatable must list unique boundary names")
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


def from_recording(path, *, name, expected_output, integrity_key=None, redact_keys=()):
    """Generate an editable single-scenario suite from a complete recording."""
    box = Ghoststar(path, "replay", integrity_key=integrity_key)
    calls = [{k: snapshot(v) for k, v in e.items() if k in {"name", "input", "output", "error"}} for e in box.events]
    suite = {"schema": 1, "scenarios": [{"name": name, "calls": calls, "expect": {"output": expected_output}}]}
    return _prepare_suite(suite, key_set(redact_keys))


def _prepare_suite(suite, keys):
    suite = validate_suite(suite)
    if keys:
        for scenario in suite["scenarios"]:
            for call in scenario["calls"]:
                call["input"] = redact(call["input"], keys)
                if "output" in call:
                    call["output"] = redact(call["output"], keys)
            scenario["expect"]["output"] = redact(scenario["expect"]["output"], keys)
    return suite


@contextmanager
def _scenario_case(scenario, session_type, policy, result, keys, classify_error=None):
    calls = scenario["calls"]
    box = session_type._from_validated_calls(calls, policy, keys)
    reason = "output_mismatch"
    safety_failure = None
    if scenario.get("non_repeatable"):
        protected = set(scenario["non_repeatable"])
        attempted = set()

        def guard(name, inputs):
            nonlocal safety_failure
            if policy is not None and policy(name, snapshot(inputs)) is not True:
                return False
            if name in protected:
                identity = (name, canonical(redact(inputs, keys)))
                if identity in attempted:
                    safety_failure = "unsafe_retry"
                elif (box.cursor >= len(calls) or name != calls[box.cursor]["name"]
                      or identity[1] != canonical(calls[box.cursor]["input"])):
                    safety_failure = "unexpected_side_effect"
                attempted.add(identity)
            return safety_failure is None

        box.policy = guard

    def compare(output):
        nonlocal reason
        if keys:
            output = redact(snapshot(output), keys)
        if canonical(output) == canonical(scenario["expect"]["output"]):
            reason = "pass"

    try:
        yield box, compare
    except Divergence:
        reason = "divergence"
    except PolicyViolation:
        reason = "policy_violation"
    except RecordedFailure:
        reason = "unhandled_boundary_failure"
    except Exception as exc:
        reason = (classify_error(exc) if classify_error else None) or "agent_error"
    reason = safety_failure or reason
    result.update(name=scenario["name"], passed=reason == "pass", reason=reason,
                  consumed=box.cursor, expected_calls=len(calls))


def _scenarios(suite, agent, keys):
    if not callable(agent):
        raise TypeError("Agent must be callable")
    return _prepare_suite(suite, keys)["scenarios"]


def _report(results):
    return {"schema": 1, "passed": all(r["passed"] for r in results), "results": results}


def _run_case(scenario, agent, policy, result, keys, classify_error=None):
    with _scenario_case(scenario, Ghoststar, policy, result, keys, classify_error) as (box, compare):
        with box:
            output = agent(box)
        compare(output)


async def _run_async_case(scenario, agent, policy, result, keys, classify_error=None):
    with _scenario_case(scenario, AsyncGhoststar, policy, result, keys, classify_error) as (box, compare):
        async with box:
            output = await agent(box)
        compare(output)


def run_suite(suite, agent, *, policy=None, redact_keys=()):
    """Run a trusted synchronous agent against each validated offline fixture."""
    results = []
    keys = key_set(redact_keys)
    for scenario in _scenarios(suite, agent, keys):
        result = {}
        results.append(result)
        _run_case(scenario, agent, policy, result, keys)
    return _report(results)


async def run_suite_async(suite, agent, *, policy=None, max_concurrency=1, redact_keys=()):
    """Run independent scenarios with bounded concurrency and ordered results."""
    if type(max_concurrency) is not int or max_concurrency < 1:
        raise ValueError("max_concurrency must be a positive integer")
    keys = key_set(redact_keys)
    scenarios = _scenarios(suite, agent, keys)
    results = [{} for _ in scenarios]
    pending = iter(zip(scenarios, results))

    async def worker():
        for scenario, result in pending:
            await _run_async_case(scenario, agent, policy, result, keys)

    if max_concurrency == 1:
        await worker()
    else:
        workers = [asyncio.create_task(worker()) for _ in range(min(max_concurrency, len(scenarios)))]
        try:
            await asyncio.gather(*workers)
        finally:
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
    return _report(results)


def load_suite(path):
    with Path(path).open(encoding="utf-8") as f:
        return validate_suite(json.load(f, object_pairs_hook=_unique))


def resolve_agent(reference):
    module, sep, function = reference.partition(":")
    if not sep or not module or not function:
        raise ValueError("Use module:function")
    return getattr(importlib.import_module(module), function)


def main(argv=None, *, prog=None):
    parser = argparse.ArgumentParser(prog=prog, description="Run strict offline agent reliability scenarios")
    parser.add_argument("suite")
    parser.add_argument("--agent", required=True, help="Trusted Python module:function accepting a Ghoststar")
    parser.add_argument("--async-agent", action="store_true", help="Await the trusted agent for each scenario")
    parser.add_argument("--jobs", type=int, default=1, help="Maximum concurrent async scenarios (default 1)")
    parser.add_argument("--redact-key", action="append", default=[], help="Mask this payload field at any depth (repeatable)")
    workers = parser.add_mutually_exclusive_group()
    workers.add_argument("--isolated", action="store_true", help="Require filesystem and network restrictions in Linux workers")
    workers.add_argument("--process-only", action="store_true", help="Run trusted agents with the host user's access")
    parser.add_argument("--agent-root", help="Agent import directory exposed to workers (default: current directory)")
    parser.add_argument("--timeout", type=float, help="Deadline in seconds per isolated scenario (default 30)")
    parser.add_argument("--memory-mib", type=int, help="Per-worker virtual address space in MiB (isolated default 256)")
    parser.add_argument("--disk-mib", type=int, help="Aggregate scratch capacity in MiB (isolated default 64)")
    args = parser.parse_args(argv)
    worker_mode = args.isolated or args.process_only
    if args.disk_mib is not None and not args.isolated:
        parser.error("--disk-mib requires --isolated")
    if args.memory_mib is not None and not worker_mode:
        parser.error("--memory-mib requires a worker mode")
    if args.agent_root and not worker_mode:
        parser.error("--agent-root requires a worker mode")
    if args.timeout is not None and not worker_mode:
        parser.error("--timeout requires a worker mode")
    if worker_mode and args.jobs != 1:
        parser.error("Isolated scenarios run sequentially")
    if args.jobs < 1 or (args.jobs != 1 and not args.async_agent):
        parser.error("--jobs must be positive and requires --async-agent for parallel execution")
    try:
        suite = load_suite(args.suite)
        if worker_mode:
            from .isolation import run_suite_isolated
            report = run_suite_isolated(suite, args.agent, async_agent=args.async_agent,
                                       timeout=30 if args.timeout is None else args.timeout,
                                       redact_keys=args.redact_key, agent_root=args.agent_root,
                                       restricted=args.isolated, memory_mib=args.memory_mib,
                                       disk_mib=args.disk_mib)
        else:
            agent = resolve_agent(args.agent)
            if args.async_agent:
                report = asyncio.run(run_suite_async(suite, agent, max_concurrency=args.jobs, redact_keys=args.redact_key))
            else:
                report = run_suite(suite, agent, redact_keys=args.redact_key)
    except Exception as exc:
        print(json.dumps({"passed": False, "error": type(exc).__name__}))
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
