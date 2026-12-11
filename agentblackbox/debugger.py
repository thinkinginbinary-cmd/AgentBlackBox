"""Build a self-contained, payload-free HTML view of validated boundary events."""
import json
import os
from html import escape
from itertools import zip_longest

from ._trace import canonical


def _shape(value):
    if isinstance(value, (dict, list)):
        kind = "object" if isinstance(value, dict) else "array"
        return f"{kind} ({len(value)} items)"
    return {str: "string", bool: "boolean", int: "number", float: "number",
            type(None): "null"}[type(value)]


def _comparison(events, baseline):
    for seq, (current, previous) in enumerate(zip_longest(events, baseline)):
        if previous is None:
            change = "additional boundary"
        elif current is None:
            change = "missing boundary"
        else:
            for field in ("name", "input", "status", "error", "output"):
                if canonical(previous.get(field)) != canonical(current.get(field)):
                    change = f"{field} changed"
                    break
            else:
                continue
        return f"First difference from baseline at #{seq:04}: {change}."
    return "All boundaries match the baseline."


def write_debugger(events, destination, *, baseline=None):
    rows = []
    failures = 0
    for event in events:
        failed = event["status"] == "error"
        failures += int(failed)
        name = escape(json.dumps(event["name"], ensure_ascii=True)[1:-1])
        outcome = "Recorded failure" if failed else "Returned " + _shape(event["output"])
        status = "Error" if failed else "OK"
        rows.append(
            f'<details class="{event["status"]}"><summary><code>#{event["seq"]:04}</code> '
            f'<strong>{status}</strong> {name}</summary>'
            f'<p>Input: {_shape(event["input"])} &middot; {outcome}</p></details>'
        )
    page = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>AgentBlackBox trace debugger</title><style>
*{box-sizing:border-box}body{max-width:54rem;margin:3rem auto;padding:0 1.25rem;
font:1rem/1.6 system-ui,sans-serif;color:#202a35;background:#f7f8fa}
details{background:white;border:1px solid #cbd2d9;border-radius:.35rem;margin:.5rem 0;padding:.65rem 1rem}
summary{cursor:pointer;overflow-wrap:anywhere}code{color:#394c62}strong{color:#155e45;margin:0 .5rem}
.error strong{color:#952725}#errors:checked~section .ok{display:none}details p{margin:.5rem 0 0}
</style><main><h1>Trace debugger</h1>"""
    page += f"<p>{len(events)} boundaries &middot; {failures} errors</p>"
    if baseline is not None:
        page += f"<p>{_comparison(events, baseline)}</p>"
    page += '<input id="errors" type="checkbox"><label for="errors"> Show only errors</label><section aria-label="Boundary timeline">'
    page += "".join(rows) + "</section></main></html>\n"
    with open(destination, "x", encoding="utf-8",
              opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
        stream.write(page)
