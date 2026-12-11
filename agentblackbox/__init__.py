"""Explicit boundary recording and offline replay for Python agents."""
import json
import os
from pathlib import Path

__version__ = "0.3.0"

class Divergence(RuntimeError): pass
class RecordedFailure(RuntimeError): pass
class PolicyViolation(RuntimeError): pass

def canonical(value):
    def check(v):
        if type(v) is dict:
            if any(type(k) is not str for k in v):
                raise TypeError("JSON keys must be strings")
            for x in v.values(): check(x)
        elif type(v) is list:
            for x in v: check(x)
        elif type(v) not in (str, int, float, bool, type(None)):
            raise TypeError("Unsupported JSON value")
    check(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

def snapshot(value):
    return json.loads(canonical(value))

def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result: raise ValueError("Duplicate JSON key")
        result[k] = v
    return result

class BlackBox:
    """Single-threaded session. Only wrapped callbacks are intercepted."""
    def __init__(self, path, mode, *, faults=None, policy=None):
        if mode not in ("record", "replay"): raise ValueError("Invalid mode")
        self.mode, self.policy = mode, policy
        self.cursor = 0
        self.closed = self.poisoned = self.busy = False
        self.events = []
        self.faults = {}
        if mode == "record":
            if faults: raise ValueError("Fault injection requires replay")
            self.file = os.fdopen(os.open(Path(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8")
            try: self._append({"schema": 1, "type": "header"})
            except BaseException:
                self.file.close()
                raise
        else:
            try:
                with Path(path).open(encoding="utf-8") as file:
                    records = [json.loads(line, object_pairs_hook=_unique) for line in file]
                if len(records) < 2 or canonical(records[0]) != canonical({"schema": 1, "type": "header"}) or canonical(records[-1]) != canonical({"type": "end", "count": len(records)-2}):
                    raise ValueError("Invalid header or footer")
                for i, e in enumerate(records[1:-1]):
                    if type(e) is not dict or e.get("type") != "call" or type(e.get("seq")) is not int or e["seq"] != i or type(e.get("name")) is not str or not e["name"]:
                        raise ValueError("Invalid event")
                    field = {"ok": "output", "error": "error"}.get(e.get("status"))
                    if not field or set(e) != {"type", "seq", "name", "input", "status", field} or (field == "error" and type(e[field]) is not str):
                        raise ValueError("Invalid event payload")
                    canonical(e)
                self.events = records[1:-1]
            except (ValueError, TypeError, UnicodeError) as exc:
                raise Divergence("Invalid or incomplete recording") from exc
            for f in snapshot(faults or []):
                if type(f) is not dict or set(f) != {"seq", "error"} or type(f["seq"]) is not int or f["seq"] not in range(len(self.events)) or f["seq"] in self.faults or type(f["error"]) is not str:
                    raise ValueError("Invalid fault specification")
                self.faults[f["seq"]] = f["error"]

    def _append(self, event):
        self.file.write(canonical(event) + "\n")
        self.file.flush()
        os.fsync(self.file.fileno())

    def call(self, name, inputs, execute=None):
        if self.closed or self.poisoned or self.busy:
            self.poisoned = True
            raise RuntimeError("Session closed, invalidated, or nested")
        self.busy = True
        before = self.cursor
        try:
            return self._call(name, inputs, execute)
        except RecordedFailure:
            if self.cursor == before:
                self.poisoned = True
            raise
        except BaseException:
            self.poisoned = True
            raise
        finally:
            self.busy = False

    def _call(self, name, inputs, execute):
        if type(name) is not str or not name: raise ValueError("Invalid boundary name")
        inputs = snapshot(inputs)
        if self.policy is not None and self.policy(name, snapshot(inputs)) is not True:
            raise PolicyViolation("Policy denied boundary at step %d" % self.cursor)
        if self.poisoned: raise RuntimeError("Session invalidated")
        if self.mode == "replay":
            if self.cursor >= len(self.events): raise Divergence("Unexpected boundary at step %d" % self.cursor)
            event = self.events[self.cursor]
            if event["name"] != name or canonical(event["input"]) != canonical(inputs):
                raise Divergence("Boundary mismatch at step %d" % self.cursor)
            self.cursor += 1
            if event["seq"] in self.faults: raise RecordedFailure(self.faults[event["seq"]])
            if event["status"] == "error": raise RecordedFailure(event["error"])
            return snapshot(event["output"])
        if not callable(execute): raise ValueError("Recording requires callback")
        event = {"type": "call", "seq": self.cursor, "name": name, "input": inputs}
        try:
            result = execute()
        except Exception as exc:
            if self.poisoned: raise RuntimeError("Session invalidated") from None
            error = type(exc).__name__
            self._append(dict(event, status="error", error=error))
            self.cursor += 1
            raise RecordedFailure(error) from None
        if self.poisoned: raise RuntimeError("Session invalidated")
        result = snapshot(result)
        self._append(dict(event, status="ok", output=result))
        self.cursor += 1
        return result

    def __enter__(self):
        if self.closed: raise RuntimeError("Session closed")
        return self

    def __exit__(self, typ, value, tb):
        self.closed = True
        if self.mode == "record":
            try:
                if not self.poisoned and (typ is None or isinstance(value, RecordedFailure)):
                    self._append({"type": "end", "count": self.cursor})
                elif typ is None:
                    raise Divergence("Recording invalidated")
            finally: self.file.close()
        elif typ is None or isinstance(value, RecordedFailure):
            if self.poisoned or self.cursor != len(self.events):
                raise Divergence("Replay incomplete: consumed %d/%d boundaries" % (self.cursor, len(self.events)))
        return False
