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

## Chaos scenarios (v0.3)

Run a four-scenario simulated payment incident, including a timeout after a successful refund and a malformed provider response:

    python -m agentblackbox.scenario examples/chaos_suite.json --agent examples.chaos_agent:agent

A scenario is a data-only JSON contract containing the exact expected sequence of boundary calls, each mock output or error, and the final expected agent output. Recovery branches may specify additional mock calls. Every unexpected, missing or mismatched boundary fails the scenario. No wrapped callback executes. Exit codes: 0 all pass, 1 regression, 2 configuration error.

Use `agentblackbox.scenario.from_recording(path, name="incident", expected_output=...)` to convert an existing trace into an editable scenario. Change the mock error/output, add the expected recovery boundaries, then run the suite in CI. Never embed secrets in fixtures. The runner executes trusted local Python code and is not a sandbox.

## Async agents (v0.4)

```python
from agentblackbox.asyncio import AsyncBlackBox

async def fetch():
    return {"status": "ok"}

async def demo():
    async with AsyncBlackBox("async.jsonl", "record") as box:
        await box.call("fetch", {}, fetch)
    async with AsyncBlackBox("async.jsonl", "replay") as box:
        assert await box.call("fetch", {}) == {"status": "ok"}
```

Async and sync recordings share the same format. Async sessions support only one in-flight boundary; cancellation or concurrent boundary calls invalidate the recording. Disk IO remains synchronous. Await all calls before exiting the session. The scenario runner still accepts synchronous agents only.

## Safety contract

- Explicit synchronous or sequential asynchronous boundaries only; no OS sandbox or whole-agent determinism.
- No live fallback during replay. Fault-induced new tool calls fail with divergence.
- Record mode executes real callbacks; crash between side effect and persistence is possible. No exactly-once guarantee.
- JSONL is plaintext; never record secrets or commit real customer data. New trace files request owner-only permissions on POSIX. Windows permissions differ.
- No parallel boundary execution, nested calls, streaming, concurrent sessions on one instance, encryption or tamper authentication.
- Exception class names are recorded, not messages. Error type fidelity is not guaranteed.
- Prototype, not a production security control.

## Roadmap

1. Portable reliability scenario contracts and explicit assertions (implemented).
2. Isolated replay worker and secret-safe fixtures.
3. MCP and model-provider adapters.
4. Incident-to-regression CI gate and visual debugging.

License pending maintainer approval. Not yet licensed for public redistribution.
