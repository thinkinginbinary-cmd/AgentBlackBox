"""Explicit field-based redaction for detached JSON payloads."""


def key_set(keys):
    if isinstance(keys, (str, bytes)):
        raise TypeError("redact_keys must be a collection of field names")
    names = set()
    for key in keys:
        if type(key) is not str or not key:
            raise ValueError("Redaction field names must be nonempty strings")
        names.add(key.casefold())
    return frozenset(names)


def redact(value, keys):
    if not keys:
        return value
    if type(value) is dict:
        return {k: "[REDACTED]" if k.casefold() in keys else redact(v, keys)
                for k, v in value.items()}
    if type(value) is list:
        return [redact(item, keys) for item in value]
    return value
