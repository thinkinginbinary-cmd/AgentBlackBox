# AgentBlackBox

Reproduce an agent incident offline and turn it into a regression test. Record observable model and tool calls, inject deterministic failures, and check whether the agent recovers without repeating a dangerous action.

AgentBlackBox runs locally on Python 3.10+ with zero core runtime dependencies. Linux workers add filesystem and network restrictions plus time, memory and scratch budgets.

## Five-minute quickstart

From a checkout with Python and pip available, create a fresh virtual environment and run the simulated checkout. On Windows, use `.venv\Scripts\python` in place of `.venv/bin/python`.

```sh
python -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/python -m agentblackbox demo --output-dir checkout-demo
.venv/bin/python -m agentblackbox inspect checkout-demo/checkout.jsonl
.venv/bin/python -m agentblackbox replay checkout-demo/regression.json --agent agentblackbox._demo:corrected
```

The demo makes one simulated charge, generates 24 seeded experiments and detects a second charge attempt after a timeout. It reduces a two-fault experiment to one fault, exports `regression.json` and verifies that the corrected agent passes. Replay the same fixture with `agentblackbox._demo:defective` to see exit code 1. The demo uses synthetic data and runs in process. There are no API keys, paid services or actual payments.

## From incident to CI

```mermaid
flowchart LR
    A[Agent with explicit boundaries] -->|Record| B[Local JSONL trace]
    B -->|Inspect| C[Trace summary or HTML debugger]
    B -->|Generate seeded failures| D[Offline scenarios]
    D -->|Replay and minimize| E[Verified failing scenario]
    E -->|Export selected fields redacted| F[Regression fixture]
    F --> G[CI replay with corrected agent]
```

| Command | Purpose |
| --- | --- |
| `inspect TRACE` | Verify the trace and list boundary statuses. Use `--html` and `--compare` for local debugging. |
| `generate TRACE --expect OUTPUT_JSON --output SUITE` | Generate seeded timeout, rate-limit, malformed, empty and eligible stale-response experiments. Review the expected outputs and specify any known recovery calls. |
| `replay SUITE --agent MODULE:FUNCTION` | Check fixture boundaries and final outputs. Add `--isolated` and `--agent-root` on supported Linux. |
| `minimize SUITE --case NAME --agent MODULE:FUNCTION --output FILE` | Reduce and confirm a failing case against its passing control. Requires restricted workers by default. |
| `export SUITE --case NAME --output FILE` | Write one scenario for CI. Repeat `--redact-key FIELD` to mask selected fields. |
| `benchmark --output RAW_JSON` | Measure the built-in synthetic reliability and overhead corpus. |

Run `agentblackbox COMMAND --help` for options. Exit codes are 0 for success, 1 for a failing replay report, and 2 for usage, configuration or artifact errors. Export writes a new file. Follow the [incident workflow](docs/chaos-experiments.md) for a complete example.

## Python API and integrations

```python
from agentblackbox import BlackBox

with BlackBox("run.jsonl", "record") as box:
    box.call("inventory.lookup", {"sku": "demo"}, lambda: {"available": True})

with BlackBox("run.jsonl", "replay") as box:
    assert box.call("inventory.lookup", {"sku": "demo"}) == {"available": True}
```

Use `AsyncBlackBox` for awaited boundaries and durable writes off the event loop. OpenAI Responses, OpenAI Chat Completions and Anthropic Messages have sync and async adapters. The MCP adapter records async tool calls. The caller supplies the live SDK client, and offline replay requires only AgentBlackBox. [API reference and setup](docs/api.md)

## Measured reliability

The checked-in Linux benchmark ran five repeats of five agents against five scenarios. It detected **4/4 planted defects** in every repeat, with **0/105 failures on labeled negative evaluations** and **100/100 matching replay comparisons**. The reference agent recovered in **20/20 fault evaluations**. Median time to first detected mutant failure was **1.43 ms**. Median traced per-call timings were **96 ns direct**, **548 µs record** and **133 µs replay**. Recording includes filesystem synchronization. These measurements cover synthetic checkout logic on an Intel Xeon Platinum 8573C. [Methodology and reproduction](benchmarks/README.md) · [Raw Linux results](benchmarks/sample-linux.json)

## Security boundaries

Replay never invokes wrapped callbacks or fills in missing responses. An unexpected call requires a fixture for that recovery path. Recording executes live callbacks and can fail after an external effect. Traces are plaintext, HMAC authentication is optional, and field redaction leaves free text and unselected fields intact. Review exports before sharing. A session supports one active boundary at a time. Provider adapters accept non-streaming JSON requests and record public SDK response fields. Use trusted agent code with the replay worker restrictions. [Threat model](docs/threat-model.md) · [Security policy](SECURITY.md)

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

Release candidate for private review. Public redistribution terms are pending maintainer approval.
