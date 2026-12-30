"""Deterministic, budgeted mutations of recorded boundary outcomes."""
import argparse
import hashlib
from itertools import combinations, islice, product, zip_longest
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import canonical, snapshot
from ._redaction import key_set
from .scenario import _prepare_suite, from_recording, load_suite, validate_suite


def _rank(seed, *parts):
    return hashlib.sha256(canonical([seed, *parts]).encode("ascii")).digest()


def _options(calls, seed):
    history = {}
    sites = []
    for i, call in enumerate(calls):
        identity = call["name"], canonical(call["input"])
        original = {k: call[k] for k in ("error", "output") if k in call}
        value = call.get("output")
        choices = [
            ("timeout", {"error": "TimeoutError"}),
            ("rate-limit", {"error": "RateLimitError"}),
            ("malformed", {"output": {"malformed": True} if isinstance(value, str) else "malformed-response"}),
            ("empty", {"output": None}),
        ]
        if identity in history:
            choices.append(("stale", {"output": history[identity]}))
        if "output" in call:
            history[identity] = value
        seen = {canonical(original)}
        options = []
        for kind, outcome in sorted(choices, key=lambda item: _rank(seed, i, item[0])):
            wire = canonical(outcome)
            if wire not in seen:
                seen.add(wire)
                options.append((i, kind, outcome))
        sites.append(options)
    return sorted(sites, key=lambda options: _rank(seed, options[0][0]))


def _plans(sites, width):
    if width == 1:
        # Cover distinct boundaries before trying a second fault on any boundary.
        for row in zip_longest(*sites):
            for mutation in row:
                if mutation is not None:
                    yield (mutation,)
    else:
        for group in combinations(sites, width):
            yield from product(*group)


def _interleave(streams):
    while streams:
        remaining = []
        for stream in streams:
            candidate = next(stream, None)
            if candidate is not None:
                yield candidate
                remaining.append(stream)
        streams = remaining


def generate(baseline, *, seed=0, budget=32, max_faults=2, non_repeatable=()):
    """Return a control and at most budget unique experiments as a portable suite."""
    if type(seed) is not int or type(budget) is not int or budget < 1:
        raise ValueError("Expected an integer seed and a positive experiment budget")
    if type(max_faults) is not int or not 1 <= max_faults <= 4:
        raise ValueError("max_faults must be between one and four")
    base = validate_suite(baseline)["scenarios"]
    if len(base) != 1 or not base[0]["calls"]:
        raise ValueError("Supply one nonempty recorded scenario")
    control = base[0]
    control["name"] = "control"
    if non_repeatable:
        if isinstance(non_repeatable, str):
            raise ValueError("Expected a collection of boundary names")
        control["non_repeatable"] = list(non_repeatable)
    suite = {"schema": 1, "scenarios": [control]}
    validate_suite(suite)
    sites = _options(control["calls"], seed)
    streams = [_plans(sites, width) for width in range(1, min(len(sites), max_faults) + 1)]
    for plan in islice(_interleave(streams), budget):
        case = snapshot(control)
        labels = []
        for i, kind, outcome in sorted(plan):
            call = case["calls"][i]
            call.pop("output", None)
            call.pop("error", None)
            call.update(snapshot(outcome))
            labels.append(f"{i}-{kind}")
        case["name"] = "+".join(labels)
        suite["scenarios"].append(case)
    return suite


def minimize(control, failing, evaluate, *, budget=64):
    """Restore individual outcomes and drop unused tail calls while preserving the finding."""
    if type(budget) is not int or budget < 4:
        raise ValueError("Minimization requires at least four evaluations")
    base, case = validate_suite({"schema": 1, "scenarios": [control, failing]})["scenarios"]
    def structure(s):
        return canonical([[c["name"], c["input"]] for c in s["calls"]])
    if (structure(base) != structure(case)
            or base.get("non_repeatable", []) != case.get("non_repeatable", [])):
        raise ValueError("Cases must share a boundary sequence and effect policy")

    def verdict(s):
        report = evaluate({"schema": 1, "scenarios": [snapshot(s)]})
        result = report["results"][0]
        return result["reason"], result["consumed"]

    if verdict(base)[0] != "pass":
        raise ValueError("Control must pass before minimizing a fault-induced failure")
    target = verdict(case)
    if target[0] not in {"unsafe_retry", "unexpected_side_effect", "output_mismatch", "divergence",
                         "policy_violation", "unhandled_boundary_failure", "agent_error"}:
        raise ValueError("Expected a reproducible agent regression")
    runs = 2
    changed = [i for i, c in enumerate(case["calls"]) if canonical(c) != canonical(base["calls"][i])]
    if not changed:
        raise ValueError("Expected at least one changed boundary outcome")
    # Repeat until a whole pass makes no progress, reserving one final confirmation.
    complete = False
    while runs < budget - 1:
        progress = False
        for i in changed.copy():
            if len(changed) == 1:
                # A fault-specific oracle may differ from the healthy one.
                break
            if runs >= budget - 1:
                break
            previous = case["calls"][i]
            case["calls"][i] = base["calls"][i]
            runs += 1
            if verdict(case) == target:
                changed.remove(i)
                progress = True
            else:
                case["calls"][i] = previous
        else:
            if not progress:
                complete = True
        if not progress:
            break
    # Preserve the expected call at the mismatch position when one exists.
    keep = target[1] + 1
    if len(case["calls"]) > keep and runs < budget - 1:
        trial = dict(case, calls=case["calls"][:keep])
        runs += 1
        if any(i < keep for i in changed) and verdict(trial) == target:
            case = trial
    case["name"] = "regression-" + failing["name"]
    if verdict(case) != target:
        raise ValueError("Failure did not reproduce on confirmation")
    return {"schema": 1, "scenarios": [case]}, {
        "reason": target[0], "consumed": target[1], "evaluations": runs + 1,
        "restored_all_removable": (complete or len(changed) == 1) and len(case["calls"]) == len(base["calls"]),
        "remaining_mutations": [i for i in changed if i < len(case["calls"])],
    }


def _write_new(path, data):
    # Complete the private file before exposing it. Concurrent writers cannot overwrite.
    tmp = NamedTemporaryFile(mode="w", encoding="utf-8", dir=Path(path).parent, delete=False)
    try:
        with tmp:
            json.dump(data, tmp, ensure_ascii=True, indent=2, allow_nan=False)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        os.link(tmp.name, path)
    finally:
        os.unlink(tmp.name)


def main(argv=None, *, prog=None):
    parser = argparse.ArgumentParser(prog=prog, description="Generate and reduce offline reliability experiments")
    commands = parser.add_subparsers(dest="command", required=True)
    gen = commands.add_parser("generate")
    gen.add_argument("recording")
    gen.add_argument("--expect", type=Path, required=True, help="JSON file containing the expected agent output")
    gen.add_argument("--output", type=Path, required=True)
    gen.add_argument("--seed", type=int, default=0)
    gen.add_argument("--budget", type=int, default=32)
    gen.add_argument("--max-faults", type=int, default=2)
    gen.add_argument("--non-repeatable", action="append", default=[])
    gen.add_argument("--redact-key", action="append", default=[])
    gen.add_argument("--integrity-key-file", type=Path)
    shrink = commands.add_parser("minimize")
    shrink.add_argument("suite")
    shrink.add_argument("--case", required=True)
    shrink.add_argument("--agent", required=True)
    shrink.add_argument("--agent-root", type=Path)
    shrink.add_argument("--async-agent", action="store_true")
    shrink.add_argument("--process-only", action="store_true", help="Trusted POSIX compatibility mode")
    shrink.add_argument("--redact-key", action="append", default=[])
    shrink.add_argument("--budget", type=int, default=64)
    shrink.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            key = args.integrity_key_file.read_bytes() if args.integrity_key_file else None
            base = from_recording(args.recording, name="control", integrity_key=key,
                                  expected_output=json.loads(args.expect.read_text(encoding="utf-8")),
                                  redact_keys=args.redact_key)
            suite = generate(base, seed=args.seed, budget=args.budget, max_faults=args.max_faults,
                             non_repeatable=args.non_repeatable)
            info = {"seed": args.seed, "experiments": len(suite["scenarios"]) - 1}
        else:
            from .isolation import run_suite_isolated
            sanitized = _prepare_suite(load_suite(args.suite), key_set(args.redact_key))
            cases = {s["name"]: s for s in sanitized["scenarios"]}
            def evaluate(suite):
                return run_suite_isolated(suite, args.agent, agent_root=args.agent_root,
                                          restricted=not args.process_only, async_agent=args.async_agent,
                                          redact_keys=args.redact_key)
            suite, info = minimize(cases["control"], cases[args.case], evaluate, budget=args.budget)
        _write_new(args.output, suite)
    except (OSError, ValueError, TypeError, RuntimeError, KeyError) as exc:
        parser.exit(2, f"Experiment configuration or verification failed ({type(exc).__name__})\n")
    print(json.dumps(info))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
