# Python API and replay operations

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

Async and sync recordings share the same format. Async recording opens the trace on context entry or the first direct call. File creation, writes, flushes, fsync and close run off the event loop. Each boundary waits for durable storage before returning. Existing-file errors are raised when the file is opened.

Await each boundary before starting another or exiting the session. If a boundary is cancelled, it drains any active write and invalidates the session. Once normal context exit starts committing the footer, cancellation waits for close and a successful commit leaves a replayable trace. Opening an existing trace for replay still reads and verifies it synchronously.

Run an async agent with the same fixture format and report using `await run_suite_async(suite, agent)` from `agentblackbox.scenario`, or pass `--async-agent` to the scenario CLI. The runner validates the whole suite up front, replays fixtures in memory, and propagates caller cancellation. To run independent cases concurrently, set `max_concurrency=4` or pass `--async-agent --jobs 4`. Each case gets its own replay session. Reports retain fixture order. Shared agent and policy state must support concurrent invocation when enabled.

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

## Secret redaction

Set `redact_keys` on a sync or async session to mask selected JSON object fields at any depth, including objects inside arrays. Matching ignores case. The original field name stays in the document and its entire value becomes the string `[REDACTED]` before writing or authenticating the record.

```python
fields = {"authorization", "api_key"}
with BlackBox("masked.jsonl", "record", redact_keys=fields) as box:
    result = box.call("account", {"authorization": credential}, fetch_account)
with BlackBox("masked.jsonl", "replay", redact_keys=fields) as box:
    saved = box.call("account", {"authorization": rotated_credential})
```

Live code receives the original result. Policies inspect the original inputs in both modes. Replay returns masked outputs and compares masked inputs, so different credential values under the same field match. Keep identity and authorization decisions in the policy or in separate, nonsecret fields.

Use the same field list with `from_recording` to sanitize an export, including its expected agent output. The original file is untouched. Pass `redact_keys` to the suite runner or repeat `--redact-key FIELD` on the CLI to mask fixture inputs, outputs and expected results. Redaction is opt-in and field-based. Free text, boundary names, scenario names, error labels and unselected fields can still carry sensitive data.

## Isolated scenario replay

Run each scenario in a fresh, restricted Linux worker. The host must support Landlock ABI 3 or later (upstream Linux 6.2+) and seccomp filtering, and have `libseccomp.so.2` with Landlock syscall definitions. Install Bubblewrap (`bwrap` with `--size` support) in the system path. The host must allow it to create an unprivileged user namespace, a private mount namespace and a bounded tmpfs.

    python -m agentblackbox.scenario examples/chaos_suite.json --agent-root examples --agent chaos_agent:agent --isolated --timeout 10

The runner validates all cases before importing agent code. Each worker gets one case, a temporary working and home directory, and a minimal environment. The parent discards worker stdout and stderr. A timeout or crash fails that case and the suite continues. Reports use `null` for consumed boundaries when the worker could not report a count. The default deadline is 30 seconds per worker. Workers run sequentially, and cleanup signals processes remaining in the worker's process group. Pass `--async-agent` for a coroutine agent.

To replay an authenticated incident, call `from_recording` with the integrity key in the parent, then pass the resulting suite to `agentblackbox.isolation.run_suite_isolated(suite, "my_agent:run", timeout=10)`. The worker receives the fixture. It imports the agent from the caller's working directory or installed packages. Set `agent_root` in the Python API to use another import directory.

The default Python API and `--isolated` install kernel restrictions before importing the agent. A setup failure reports `worker_restrictions_unavailable` and leaves the agent unexecuted. Use `--agent-root` or `agent_root` to select a narrow directory containing the agent and its fixtures. The worker can read that entire directory, AgentBlackBox and the interpreter's standard and installed package directories. Keep credentials outside those roots. Only the per-case scratch directory permits ordinary file creation, writes and deletion.

The syscall filter denies external sockets, including loopback, UDP and named Unix sockets. A local Unix socket pair supports the asyncio event loop. Process and thread creation, program execution and filesystem metadata changes such as chmod are also denied. Libraries requiring external native resources or additional syscalls may fail inside this profile. Each case inherits only its fixture, report channel and discarded output streams.

### Worker resource budgets

Each restricted case defaults to **256 MiB of virtual address space** and **64 MiB of scratch file data**. Configure positive integer MiB values with `--memory-mib` and `--disk-mib`, or the `memory_mib` and `disk_mib` arguments to `run_suite_isolated`.

    python -m agentblackbox.scenario examples/chaos_suite.json --agent-root examples --agent chaos_agent:agent --isolated --memory-mib 128 --disk-mib 8

The address-space limit (`RLIMIT_AS`) includes the interpreter, imported libraries and memory mappings. The worker installs it before decoding the fixture and respects tighter inherited limits. Scratch uses a private tmpfs with a shared block quota across files. A per-file length limit also bounds sparse files. The mount disappears when the worker exits, including after a timeout. Scratch pages and kernel metadata are accounted separately from process address space. The parent process and its fixture preparation run outside these per-worker budgets.

An unhandled allocation failure reports `worker_memory_limit`. An unhandled scratch capacity or file-length error reports `worker_disk_limit`. Agents can handle these errors and complete the case. Otherwise the suite records the failure and continues with a fresh budget for the next case. An unavailable confinement backend fails before agent import.

Some path metadata remains observable, and the worker computes its own report. Trusted POSIX process-only replay (`--process-only` or `restricted=False`) uses the host user's filesystem and network access. It accepts an explicit address-space limit per process. Aggregate scratch quotas require restricted mode.

## Fault injection and trace debugging

To test an unexpected response, pass `faults=[{"seq": 0, "output": {"status": "unknown"}}]` during replay. A fault can replace either a success or failure with one JSON output or one error. The replay engine still enforces policy, matches inputs and requires complete consumption. Use a scenario to define additional calls on a recovery path.

Generate a self-contained HTML debugger with expandable boundary details, an errors-only filter and an optional first-difference comparison.

    python -m agentblackbox current.jsonl --html incident.html --compare baseline.jsonl

For authenticated traces add `--integrity-key-file /run/secrets/agentblackbox-key`. Both recordings must pass the same integrity policy. Open the new HTML file locally. It contains boundary names, outcomes and JSON shapes. Payload values, object keys and error strings are omitted. Boundary names should be safe to share.

## Safety contract

- Live recording intercepts explicit synchronous or sequential asynchronous boundaries. Restricted Linux replay adds OS-enforced filesystem and network controls.
- No live fallback during replay. Fault-induced new tool calls fail with divergence.
- Record mode executes real callbacks; crash between side effect and persistence is possible. No exactly-once guarantee.
- JSONL is plaintext; never record secrets or commit real customer data. New trace files request owner-only permissions on POSIX. Windows permissions differ.
- Each session supports one active boundary. Streaming and parallel calls within a session are unsupported. Authenticated traces provide integrity. Confidentiality depends on the storage layer.
- Exception class names are recorded, not messages. Error type fidelity is not guaranteed.
- Run trusted code. Worker reports are computed by the worker itself.

## Operational limits

Async recording snapshots JSON on the event loop. Replay loads the full validated trace into memory. Review the [replay trust boundaries](threat-model.md) and [chaos workflow](chaos-experiments.md).

## OpenAI and Anthropic

Install the official `openai` or `anthropic` client in the application that records live calls. The adapters accept configured SDK clients and use `model_dump(mode="json", by_alias=True)` on the endpoint response. The JSON preserves public structured content and tool-call arguments. Tool execution is a separate boundary.

```python
from agentblackbox import BlackBox
from agentblackbox.providers import openai_responses

request = {"model": model, "input": "Return the current order status."}
with BlackBox("provider.jsonl", "record", redact_keys={"api_key"}) as box:
    response = openai_responses(box, client=openai_client, **request)
with BlackBox("provider.jsonl", "replay", redact_keys={"api_key"}) as box:
    recorded = openai_responses(box, **request)
```

Use `openai_chat` with Chat Completions requests or `anthropic_messages` with Messages requests. Prefix each function with `async_` and pass an `AsyncBlackBox` and the corresponding async SDK client for awaited requests. Sync and async calls to the same endpoint use the same boundary name.

Pass endpoint requests as JSON keyword arguments. Configure credentials, transport settings, timeouts and SDK retry policy on the client. Per-call transport overrides and streaming are unsupported. SDK exceptions become `RecordedFailure` with the class name. SDK-managed retries occur within one recorded boundary. Manage client lifetime in application code. Some SDK parse helpers return richer local types than the JSON response, so call the standard create endpoint with a JSON response schema when testing structured output.
