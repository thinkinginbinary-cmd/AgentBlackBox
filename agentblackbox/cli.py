"""Unified CLI with compatibility for existing recording-inspection invocations."""
import argparse
from pathlib import Path
import sys


_COMMANDS = {
    "inspect": "Validate a recording or render its local debugger",
    "replay": "Run an agent against offline scenario fixtures",
    "generate": "Generate seeded failure experiments from a recording",
    "minimize": "Reduce and verify a failing experiment",
    "export": "Export one sanitized scenario for CI",
    "benchmark": "Run the built-in offline reliability benchmark",
    "demo": "Reproduce and fix a simulated payment retry",
    "studio": "Open the offline visual reliability workstation",
}


def _inspect(argv):
    from . import BlackBox, Divergence
    from .debugger import write_debugger

    parser = argparse.ArgumentParser(prog="agentblackbox inspect", description="Validate and inspect a recording without printing payloads")
    parser.add_argument("recording")
    parser.add_argument("--integrity-key-file", type=Path, help="Read the raw HMAC key from a file")
    parser.add_argument("--html", type=Path, help="Create a local HTML trace debugger at a new path")
    parser.add_argument("--compare", metavar="BASELINE", help="Locate the first difference in the HTML debugger")
    args = parser.parse_args(argv)
    if args.compare and not args.html:
        parser.error("--compare requires --html")
    try:
        key = args.integrity_key_file.read_bytes() if args.integrity_key_file else None
        box = BlackBox(args.recording, "replay", integrity_key=key)
        if args.html:
            baseline = BlackBox(args.compare, "replay", integrity_key=key).events if args.compare else None
            write_debugger(box.events, args.html, baseline=baseline)
        else:
            for event in box.events:
                print(f"{event['seq']:04d} {event['status']:5s} {ascii(event['name'])}")
        print(f"{len(box.events)} boundaries; schema valid")
    except (Divergence, OSError, ValueError) as exc:
        parser.exit(2, f"Inspection failed: {exc}\n")
    return 0


def _export(argv):
    import json
    from ._redaction import key_set
    from .chaos import _write_new
    from .scenario import _prepare_suite, load_suite

    parser = argparse.ArgumentParser(prog="agentblackbox export", description=_COMMANDS["export"])
    parser.add_argument("suite")
    parser.add_argument("--case", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--redact-key", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        source = load_suite(args.suite)
        case = next((s for s in source["scenarios"] if s["name"] == args.case), None)
        if case is None:
            parser.error("Case not found in suite")
        sanitized = _prepare_suite({"schema": 1, "scenarios": [case]}, key_set(args.redact_key))
        _write_new(args.output, sanitized)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        parser.exit(2, f"Export failed ({type(exc).__name__}). Check the suite and use a new output path.\n")
    print(json.dumps({"exported": True}))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in {"-h", "--help"}:
        parser = argparse.ArgumentParser(description="Record, replay and test observable agent behavior",
                                         epilog="Run agentblackbox COMMAND --help for command options.")
        commands = parser.add_subparsers(dest="command")
        for command, description in _COMMANDS.items():
            commands.add_parser(command, help=description)
        parser.print_help()
        return 0 if argv else 2

    command, *args = argv
    if command == "replay":
        from .scenario import main as replay
        return replay(args, prog="agentblackbox replay")
    if command in {"generate", "minimize"}:
        from .chaos import main as chaos
        return chaos([command, *args], prog="agentblackbox")
    if command == "export":
        return _export(args)
    if command == "benchmark":
        from ._benchmark_cli import main as benchmark
        return benchmark(args)
    if command == "studio":
        from .studio import main as studio
        return studio(args)
    if command == "demo":
        from ._demo import main as demo
        return demo(args)

    return _inspect(args if command == "inspect" else argv)
