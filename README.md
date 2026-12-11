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

Async and sync recordings share the same format. Async sessions support only one in-flight boundary; cancellation or concurrent boundary calls invalidate the recording. Disk IO remains synchronous. Await all calls before exiting the session. Run an async agent with the same fixture format and report using `await run_suite_async(suite, agent)` from `agentblackbox.scenario`, or pass `--async-agent` to the scenario CLI. The runner validates the whole suite up front, replays fixtures in memory, and propagates caller cancellation. To run independent cases concurrently, set `max_concurrency=4` or pass `--async-agent --jobs 4`. Each case gets its own replay session. Reports retain fixture order. Shared agent and policy state must support concurrent invocation when enabled.

## MCP tool calls

Install the SDK for live recording with `python -m pip install '.[mcp]'`. The adapter takes an initialized Python MCP SDK v1 client session. Choose a stable, non-secret server ID so tools with the same name on different servers have distinct replay inputs.

```python
from agentblackbox.asyncio import AsyncBlackBox
from agentblackbox.mcp import call_tool

async def check_inventory(session):
    args = {"sku": "demo"}
    async with AsyncBlackBox("inventory.jsonl", "record") as box:
        original = await call_tool(box, "inventory", "lookup", args, session=session)
    async with AsyncBlackBox("inventory.jsonl", "replay") as box:
        assert await call_tool(box, "inventory", "lookup", args) == original
```

The return value is a JSON dictionary preserving MCP field aliases, content blocks, structured results, and tool-level `isError`. Transport exceptions become `RecordedFailure`. Replay runs without the SDK or a connection. The caller owns session initialization, credentials, timeouts, and teardown.

## Authenticated traces

Pass the same `integrity_key` to the recorder, replayer, and `from_recording` to require authentication. Generate at least 32 random bytes once and store them separately from the trace, for example in a secret manager. The CLI accepts a key file containing the exact raw bytes.

```python
from pathlib import Path
from agentblackbox import BlackBox

key = Path("/run/secrets/agentblackbox-key").read_bytes()
with BlackBox("signed.jsonl", "record", integrity_key=key) as box:
    box.call("lookup", {"id": 7}, lambda: {"status": "ok"})
with BlackBox("signed.jsonl", "replay", integrity_key=key) as box:
    assert box.call("lookup", {"id": 7}) == {"status": "ok"}
```

Keyed mode requires a schema 2 trace with a valid HMAC-SHA256 over the header, boundary records and final count. Validation completes before the first boundary can run. Unkeyed mode reads and writes legacy schema 1. Configure keyed mode wherever trace authenticity is required. Anyone holding the key can produce valid traces. Protect against substitution of a different valid recording at the application level when incident identity matters.

The trace reader accepts up to 64 MiB by default. Set `max_trace_bytes` on a replay session to change the limit. Inputs and outputs are plaintext in both formats. Exported scenario suites contain the payloads and have their own trust boundary.

## Fault injection and trace debugging

To test an unexpected response, pass `faults=[{"seq": 0, "output": {"status": "unknown"}}]` during replay. A fault can replace either a success or failure with one JSON output or one error. The replay engine still enforces policy, matches inputs and requires complete consumption. Use a scenario to define additional calls on a recovery path.

Generate a self-contained HTML debugger with expandable boundary details, an errors-only filter and an optional first-difference comparison.

    python -m agentblackbox current.jsonl --html incident.html --compare baseline.jsonl

For authenticated traces add `--integrity-key-file /run/secrets/agentblackbox-key`. Both recordings must pass the same integrity policy. Open the new HTML file locally. It contains boundary names, outcomes and JSON shapes. Payload values, object keys and error strings are omitted. Boundary names should be safe to share.

## Safety contract

- Explicit synchronous or sequential asynchronous boundaries only; no OS sandbox or whole-agent determinism.
- No live fallback during replay. Fault-induced new tool calls fail with divergence.
- Record mode executes real callbacks; crash between side effect and persistence is possible. No exactly-once guarantee.
- JSONL is plaintext; never record secrets or commit real customer data. New trace files request owner-only permissions on POSIX. Windows permissions differ.
- Each session supports one active boundary. Streaming and parallel calls within a session are unsupported. Authenticated traces provide integrity. Confidentiality depends on the storage layer.
- Exception class names are recorded, not messages. Error type fidelity is not guaranteed.
- Prototype, not a production security control.

## Remaining engineering limits

Recording performs synchronous durable writes, including on the async API. Trace authentication covers the recording, while agents and policy functions execute as trusted local Python. Isolated worker execution, secret redaction, and model-provider adapters remain open.

License pending maintainer approval. Not yet licensed for public redistribution.
