<img src="docs/assets/logo.svg" width="56" align="right" alt="Ghoststar trace mark">

# Ghoststar

[JavaScript version](https://github.com/thinkinginbinary-cmd/PARALLAX)

**Find agent failures before production finds them.**

A timeout may mean a payment went through. An empty tool response may look like success. Ghoststar records observable model and tool calls, replays them offline with injected faults, and exports the failure as a regression test.

[![CI](https://github.com/thinkinginbinary-cmd/AgentBlackBox/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/thinkinginbinary-cmd/AgentBlackBox/actions/workflows/ci.yml)
[![Python 3.10–3.14](https://img.shields.io/badge/Python-3.10%E2%80%933.14-3776ab)](#five-minute-quickstart)
[![Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-206b5a)](LICENSE)
[![Release candidate 0.6.0rc1](https://img.shields.io/badge/release_candidate-0.6.0rc1-375173)](https://github.com/thinkinginbinary-cmd/AgentBlackBox/releases/tag/v0.6.0rc1)

[Studio](#studio) · [Quickstart](#five-minute-quickstart) · [API](docs/api.md) · [CLI](docs/cli.md) · [Roadmap](ROADMAP.md) · [Report an issue](https://github.com/thinkinginbinary-cmd/AgentBlackBox/issues/new/choose)

<img src="docs/assets/banner.svg" width="600" alt="Ghoststar, behavioral fault testing for AI agents">

Ghoststar runs locally on Python 3.10+ with zero core runtime dependencies. Linux workers add filesystem and network restrictions plus time, memory and scratch budgets.

## Studio

`ghoststar studio` opens a standalone offline investigation workstation. Load JSONL traces, compare boundaries by sequence, inspect regression outcomes and compare benchmark runs. The built-in checkout demo shows how an unsafe retry becomes an exported, replayable fixture.

### Failure Microscope

Turn agent failures into reproducible regression tests. Inspect injected faults, reduce the scenario to a smaller reproducible case, compare defective and corrected behavior, and export a reusable regression fixture.

![Failure Microscope with the charge boundary selected, one retained timeout, and side-by-side results showing that the defective agent fails and the corrected agent passes](docs/studio-images/failure-microscope.png)

*The synthetic checkout demo detects an unsafe payment retry, reduces two injected faults to one, and verifies that the corrected agent passes.*

<details>
<summary>Time Machine in graphite</summary>

![Studio Time Machine with sequence-aligned tracks and regression results in graphite](docs/studio-images/time-machine-dark.png)

</details>

[Windows wheel installation and Studio guide](docs/studio.md)

## Five-minute quickstart

Clone the repository, create a fresh virtual environment and run the simulated checkout. On Windows, use `.venv\Scripts\python` in place of `.venv/bin/python`.

```sh
git clone https://github.com/thinkinginbinary-cmd/AgentBlackBox.git
cd AgentBlackBox
python -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/python -m ghoststar demo --output-dir checkout-demo
.venv/bin/python -m ghoststar inspect checkout-demo/checkout.jsonl
.venv/bin/python -m ghoststar replay checkout-demo/regression.json --agent ghoststar._demo:corrected
```

The demo makes one simulated charge, generates 24 seeded experiments and detects a second charge attempt after a timeout. It reduces a two-fault experiment to one fault, exports `regression.json` and verifies that the corrected agent passes. Replay the same fixture with `ghoststar._demo:defective` to see exit code 1. The demo uses synthetic data and runs in process. There are no API keys, paid services or actual payments.

Actual output from the installed demo:

```json
{
  "simulated_charges": 1,
  "experiments": 24,
  "discovered_case": "0-timeout+1-timeout",
  "finding": "unsafe_retry",
  "remaining_mutations": [1],
  "fixed_passed": true
}
```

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

Run `ghoststar COMMAND --help` for options. Exit codes are 0 for success, 1 for a failing replay report, and 2 for usage, configuration or artifact errors. Export writes a new file. Follow the [incident workflow](docs/chaos-experiments.md) for a complete example.

## Python API and integrations

```python
from ghoststar import Ghoststar

with Ghoststar("run.jsonl", "record") as box:
    box.call("inventory.lookup", {"sku": "demo"}, lambda: {"available": True})

with Ghoststar("run.jsonl", "replay") as box:
    assert box.call("inventory.lookup", {"sku": "demo"}) == {"available": True}
```

Use `AsyncGhoststar` for awaited boundaries and durable writes off the event loop. OpenAI Responses, OpenAI Chat Completions and Anthropic Messages have sync and async adapters. The MCP adapter records async tool calls. The caller supplies the live SDK client, and offline replay requires only Ghoststar. [API reference and setup](docs/api.md)

## Measured reliability

The checked-in Linux benchmark ran five repeats of five agents against five scenarios. It detected **4/4 planted defects** in every repeat, with **0/105 failures on labeled negative evaluations** and **100/100 matching replay comparisons**. The reference agent recovered in **20/20 fault evaluations**. Median time to first detected mutant failure was **1.43 ms**. Median traced per-call timings were **96 ns direct**, **548 µs record** and **133 µs replay**. Recording includes filesystem synchronization. These measurements cover synthetic checkout logic on an Intel Xeon Platinum 8573C. [Methodology and reproduction](benchmarks/README.md) · [Raw Linux results](benchmarks/sample-linux.json)

## How it fits alongside other tools

| Tool | Documented focus | Where it fits |
| --- | --- | --- |
| Ghoststar | Strict offline boundary replay, seeded faults, fixture reduction | Test how agent code handles a recorded boundary failure. |
| LangSmith | Datasets, experiments and evaluator scores | Compare behavior or output quality across examples and application versions. |
| Langfuse | Tracing and dataset experiments with custom evaluators | Trace deployed applications and evaluate prompts or changes against a dataset. |
| WireMock | HTTP stubs, response faults and transport delays | Exercise a live HTTP client's behavior under protocol-level faults. |

The projects serve overlapping workflows. The synthetic benchmark above measures Ghoststar alone. [LangSmith evaluation](https://docs.langchain.com/langsmith/evaluate-llm-application) · [Langfuse experiments](https://langfuse.com/docs/evaluation/experiments/experiments-via-sdk) · [WireMock fault simulation](https://wiremock.org/docs/simulating-faults/)

## Security boundaries

Replay never invokes wrapped callbacks or fills in missing responses. An unexpected call requires a fixture for that recovery path. Recording executes live callbacks and can fail after an external effect. Traces are plaintext, HMAC authentication is optional, and field redaction leaves free text and unselected fields intact. Review exports before sharing. A session supports one active boundary at a time. Provider adapters accept non-streaming JSON requests and record public SDK response fields. Use trusted agent code with the replay worker restrictions. [Threat model](docs/threat-model.md) · [Security policy](SECURITY.md)

[Contributing](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Changelog](CHANGELOG.md) · [Citation](CITATION.cff)

## Migrating from AgentBlackBox

Install this checkout in a fresh environment. Change `agentblackbox` imports and command prefixes to `ghoststar`. Use `ghoststar-py` when both versions are installed. `BlackBox` and `AsyncBlackBox` remain aliases for `Ghoststar` and `AsyncGhoststar` in their respective modules. Existing recordings still load.
