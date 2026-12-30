"""Explicit boundary recording and offline replay for Python agents."""
import os
from contextlib import contextmanager
from pathlib import Path

from ._redaction import key_set, redact
from ._trace import (
    DEFAULT_MAX_TRACE_BYTES, authenticator, canonical, footer, header,
    read_events, snapshot,
)

__version__ = "0.6.0rc1"


class Divergence(RuntimeError): pass
class RecordedFailure(RuntimeError): pass
class PolicyViolation(RuntimeError): pass


def _fault_map(faults, count):
    result = {}
    if faults is None:
        return result
    if type(faults) is not list:
        raise ValueError("Faults must be a list")
    for fault in snapshot(faults):
        if type(fault) is not dict or set(fault) not in ({"seq", "error"}, {"seq", "output"}):
            raise ValueError("Fault requires one error or output")
        seq = fault["seq"]
        if type(seq) is not int or seq not in range(count) or seq in result:
            raise ValueError("Invalid or duplicate fault sequence")
        if "error" in fault and type(fault["error"]) is not str:
            raise ValueError("Invalid fault error")
        result[seq] = fault
    return result


class Ghoststar:
    """Single-threaded session. Only wrapped callbacks are intercepted."""

    def __init__(self, path, mode, *, faults=None, policy=None, integrity_key=None,
                 max_trace_bytes=DEFAULT_MAX_TRACE_BYTES, redact_keys=()):
        if mode not in ("record", "replay"):
            raise ValueError("Invalid mode")
        if type(max_trace_bytes) is not int or max_trace_bytes <= 0:
            raise ValueError("max_trace_bytes must be a positive integer")
        self._initialize(mode, policy, key_set(redact_keys))
        self._mac = authenticator(integrity_key)
        if mode == "record":
            if faults:
                raise ValueError("Fault injection requires replay")
            self._open_record(path)
        else:
            try:
                self.events = read_events(path, self._mac, max_trace_bytes)
            except (ValueError, TypeError, RecursionError) as exc:
                raise Divergence("Invalid or incomplete recording") from exc
            self.faults = _fault_map(faults, len(self.events))

    def _open_record(self, path):
        fd = os.open(Path(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        self.file = os.fdopen(fd, "wb")
        try:
            self._append(header(self._mac))
        except BaseException:
            self.file.close()
            raise

    def _initialize(self, mode, policy, redact_keys):
        self._redact_keys = redact_keys
        self.mode, self.policy = mode, policy
        self.cursor = 0
        self.closed = self.poisoned = self.busy = self._entered = False
        self.events = []
        self.faults = {}

    @classmethod
    def _from_validated_calls(cls, calls, policy, redact_keys):
        """Construct an offline session from already validated, detached suite data."""
        box = cls.__new__(cls)
        box._initialize("replay", policy, redact_keys)
        box.events = [dict(call, seq=i, type="call", status="error" if "error" in call else "ok")
                      for i, call in enumerate(calls)]
        return box

    def _append(self, event):
        raw = (canonical(event) + "\n").encode("ascii")
        self.file.write(raw)
        self.file.flush()
        os.fsync(self.file.fileno())
        if self._mac is not None and event["type"] != "end":
            self._mac.update(raw)

    @contextmanager
    def _boundary(self, name, inputs):
        if self.closed or self.poisoned or self.busy:
            self.poisoned = True
            raise RuntimeError("Session closed, invalidated, or concurrent")
        self.busy = True
        before = self.cursor
        try:
            if type(name) is not str or not name:
                raise ValueError("Invalid boundary name")
            inputs = snapshot(inputs)
            if self.policy is not None and self.policy(name, snapshot(inputs)) is not True:
                raise PolicyViolation("Policy denied boundary at step %d" % before)
            self._check_active()
            yield {"type": "call", "seq": before, "name": name, "input": redact(inputs, self._redact_keys)}
        except RecordedFailure:
            if self.cursor == before:
                self.poisoned = True
            raise
        except BaseException:
            self.poisoned = True
            raise
        finally:
            self.busy = False

    def _check_active(self):
        if self.poisoned or self.closed:
            raise RuntimeError("Session invalidated")

    def _replay(self, call):
        if self.cursor >= len(self.events):
            raise Divergence("Unexpected boundary at step %d" % self.cursor)
        event = self.events[self.cursor]
        if event["name"] != call["name"] or canonical(redact(event["input"], self._redact_keys)) != canonical(call["input"]):
            raise Divergence("Boundary mismatch at step %d" % self.cursor)
        outcome = self.faults.get(self.cursor, event)
        self.cursor += 1
        if "error" in outcome:
            raise RecordedFailure(outcome["error"])
        return redact(snapshot(outcome["output"]), self._redact_keys)

    def _record_failure(self, event, exc):
        self._check_active()
        error = type(exc).__name__
        self._append(dict(event, status="error", error=error))
        self.cursor += 1
        raise RecordedFailure(error) from None

    def _result_event(self, event, result):
        self._check_active()
        result = snapshot(result)
        return result, dict(event, status="ok", output=redact(result, self._redact_keys))

    def _record_result(self, event, result):
        result, event = self._result_event(event, result)
        self._append(event)
        self.cursor += 1
        return result

    def call(self, name, inputs, execute=None):
        with self._boundary(name, inputs) as event:
            if self.mode == "replay":
                return self._replay(event)
            if not callable(execute):
                raise ValueError("Recording requires callback")
            try:
                result = execute()
            except Exception as exc:
                self._record_failure(event, exc)
            return self._record_result(event, result)

    def __enter__(self):
        if self._entered or self.closed or self.busy:
            self.poisoned = True
            raise RuntimeError("Session closed or already entered")
        self._entered = True
        return self

    def __exit__(self, typ, value, tb):
        self.closed = True
        try:
            if self.busy:
                self.poisoned = True
                raise RuntimeError("Finish all boundary calls before closing")
            if typ is None or isinstance(value, RecordedFailure):
                if self.poisoned:
                    raise Divergence("Session invalidated")
                if self.mode == "record":
                    offset = self.file.tell()
                    try:
                        self._append(footer(self.cursor, self._mac))
                    except BaseException:
                        # A failed fsync can leave a complete-looking footer in
                        # the page cache. Revoke it before releasing the file.
                        self.file.truncate(offset)
                        self.file.flush()
                        os.fsync(self.file.fileno())
                        raise
                elif self.cursor != len(self.events):
                    raise Divergence("Replay incomplete: consumed %d/%d boundaries" % (self.cursor, len(self.events)))
        finally:
            if self.mode == "record":
                self.file.close()
        return False


BlackBox = Ghoststar
