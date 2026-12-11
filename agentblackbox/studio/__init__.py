"""Generate a standalone, offline investigation workstation."""
import argparse
import base64
import hashlib
from importlib.resources import files
import json
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
import webbrowser

from .. import _demo
from .._trace import read_events, DEFAULT_MAX_TRACE_BYTES
from ..scenario import load_suite, run_suite


def _demo_data():
    with TemporaryDirectory(prefix="abb-studio-demo-") as directory:
        root = Path(directory) / "checkout"
        summary = _demo.demonstrate(root)
        suite = load_suite(root / "experiments.json")
        fixture = load_suite(root / "regression.json")
        return {
            "summary": summary,
            "events": read_events(root / "checkout.jsonl", None, DEFAULT_MAX_TRACE_BYTES),
            "control": suite["scenarios"][0],
            "experiment": next(case for case in suite["scenarios"]
                               if case["name"] == summary["discovered_case"]),
            "results": run_suite(suite, _demo.defective)["results"],
            "fixture": fixture,
            "defective": run_suite(fixture, _demo.defective)["results"][0],
            "corrected": run_suite(fixture, _demo.corrected)["results"][0],
        }


def write_studio(destination, *, demo=True):
    resources = files(__package__)
    css = resources.joinpath("studio.css").read_text(encoding="utf-8")
    js = resources.joinpath("studio.js").read_text(encoding="utf-8")

    def digest(source):
        return base64.b64encode(hashlib.sha256(source.encode("utf-8")).digest()).decode("ascii")

    html = resources.joinpath("index.html").read_text(encoding="utf-8")
    data = json.dumps(_demo_data() if demo else None, ensure_ascii=True).replace("<", "\\u003c")
    for token, value in {"@@STYLE@@": css, "@@SCRIPT@@": js, "@@DATA@@": data,
                         "@@STYLE_HASH@@": digest(css), "@@SCRIPT_HASH@@": digest(js)}.items():
        html = html.replace(token, value)
    with Path(destination).open("x", encoding="utf-8", newline="\n") as output:
        output.write(html)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agentblackbox studio", description=__doc__)
    parser.add_argument("--output", type=Path, help="Write Studio to a new HTML file")
    parser.add_argument("--no-open", action="store_true", help="Print the local path without opening a browser")
    parser.add_argument("--empty", action="store_true", help="Start without the synthetic demo")
    args = parser.parse_args(argv)
    try:
        path = args.output
        if path is None:
            path = Path(mkdtemp(prefix="agentblackbox-studio-")) / "studio.html"
        write_studio(path, demo=not args.empty)
        print(path.resolve())
        if not args.no_open and not webbrowser.open(path.resolve().as_uri()):
            print("Open the printed HTML file in your browser.")
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"Studio launch failed: {exc}\n")
    return 0
