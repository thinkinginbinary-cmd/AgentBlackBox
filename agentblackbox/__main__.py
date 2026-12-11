import argparse
from pathlib import Path

from . import BlackBox, Divergence
from .debugger import write_debugger


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate and inspect a recording without printing payloads")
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


if __name__ == "__main__":
    raise SystemExit(main())
