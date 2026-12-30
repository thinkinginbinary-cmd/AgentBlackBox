"""Trace wire format, strict JSON values and optional authentication."""
import hmac
import json
from pathlib import Path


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


DEFAULT_MAX_TRACE_BYTES = 64 * 1024 * 1024


def authenticator(key):
    if key is None:
        return None
    if type(key) is not bytes or len(key) < 32:
        raise ValueError("integrity_key must contain at least 32 bytes")
    return hmac.new(key, b"AgentBlackBox schema 2\x00", "sha256")


def header(mac):
    return {"type": "header", "schema": 1 if mac is None else 2}


def footer(count, mac):
    end = {"type": "end", "count": count}
    if mac is not None:
        digest = mac.copy()
        digest.update(canonical(end).encode("ascii"))
        end["hmac_sha256"] = digest.hexdigest()
    return end


def validate_event(event, seq):
    if type(event) is not dict or event.get("type") != "call":
        raise ValueError("Invalid event")
    if type(event.get("seq")) is not int or event["seq"] != seq:
        raise ValueError("Invalid sequence")
    if type(event.get("name")) is not str or not event["name"]:
        raise ValueError("Invalid boundary name")
    field = {"ok": "output", "error": "error"}.get(event.get("status"))
    if not field or set(event) != {"type", "seq", "name", "input", "status", field}:
        raise ValueError("Invalid event fields")
    if field == "error" and type(event[field]) is not str:
        raise ValueError("Invalid recorded error")
    canonical(event)


def read_events(path, mac, limit):
    events = []
    with Path(path).open("rb") as stream:
        def next_record():
            nonlocal limit
            raw = stream.readline(limit + 1)
            limit -= len(raw)
            if limit < 0:
                raise ValueError("Trace exceeds replay byte limit")
            return raw

        raw = next_record()
        first = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if canonical(first) != canonical(header(mac)):
            raise ValueError("Invalid trace header for configured integrity mode")
        if mac is not None:
            mac.update(raw)
        while raw := next_record():
            event = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
            if type(event) is dict and event.get("type") == "end":
                expected = footer(len(events), mac)
                if mac is not None:
                    tag = event.pop("hmac_sha256", None)
                    if type(tag) is not str or not hmac.compare_digest(tag, expected.pop("hmac_sha256")):
                        raise ValueError("Trace authentication failed")
                if canonical(event) != canonical(expected) or next_record():
                    raise ValueError("Invalid trace footer")
                return events
            validate_event(event, len(events))
            if mac is not None:
                mac.update(raw)
            events.append(event)
    raise ValueError("Missing trace footer")
