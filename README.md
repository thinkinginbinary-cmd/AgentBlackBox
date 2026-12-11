# AgentBlackBox

**Reproduce agent incidents. Test failure recovery. Prevent regressions.**

Experimental local-first Python reliability toolkit for explicitly wrapped AI agent boundaries. Zero runtime dependencies.

## Quickstart

Python 3.10+.

    python -m unittest discover -s tests -v
    python -m examples.refund

```python
from agentblackbox import BlackBox

with BlackBox("run.jsonl", "record") as box:
    box.call("lookup", {"id": 7}, lambda: {"status": "ok"})

with BlackBox("run.jsonl", "replay") as box:
    assert box.call("lookup", {"id": 7}) == {"status": "ok"}
```

Replay never executes the supplied callback. Boundary name, sequence and canonical JSON inputs must match. Errors become RecordedFailure in both modes. Inject failures with faults=[{"seq": 0, "error": "Timeout"}]. A trusted policy callback must return True to permit each call. Inspect a trace with python -m agentblackbox run.jsonl.

## Safety contract

- Explicit synchronous boundaries only; no OS sandbox or whole-agent determinism.
- No live fallback during replay. Fault-induced new tool calls fail with divergence.
- Record mode executes real callbacks; crash between side effect and persistence is possible. No exactly-once guarantee.
- JSONL is plaintext; never record secrets or commit real customer data. New trace files request owner-only permissions on POSIX. Windows permissions differ.
- No async, nested calls, streaming, concurrent sessions on one instance, encryption or tamper authentication.
- Exception class names are recorded, not messages. Error type fidelity is not guaranteed.
- Prototype, not a production security control.

## Roadmap

1. Portable reliability scenario contracts and explicit assertions.
2. Isolated replay worker and secret-safe fixtures.
3. MCP and model-provider adapters.
4. Incident-to-regression CI gate and visual debugging.

License pending maintainer approval. Not yet licensed for public redistribution.
