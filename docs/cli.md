# Command-line reference

Run `agentblackbox COMMAND --help` for all flags. Exit 0 indicates success. Replay uses exit 1 for a failing report. Exit 2 indicates a usage, configuration or artifact error.

| Command | Inputs and output |
| --- | --- |
| `inspect TRACE` | Read a completed JSONL trace. `--integrity-key-file PATH` accepts raw key bytes. `--html FILE` writes a local debugger. With HTML, `--compare TRACE` compares a baseline with the same authentication settings. |
| `generate TRACE --expect JSON --output SUITE` | Generate a control and seeded faults. Change seed, experiment count and combination width with `--seed`, `--budget` and `--max-faults`. Declare protected effects with repeated `--non-repeatable NAME`. |
| `replay SUITE --agent MODULE:FUNCTION` | Emit an ordered JSON report. `--async-agent` awaits the agent. `--jobs N` runs in-process async cases concurrently. |
| `minimize SUITE --case NAME --agent MODULE:FUNCTION --output FILE` | Require a passing control, reduce a failing case within `--budget` and verify the remaining failure. |
| `export SUITE --case NAME --output FILE` | Copy one scenario with selected fields masked. Repeat `--redact-key FIELD` across sensitive field names. |
| `benchmark --output RAW_JSON` | Write raw synthetic reliability and overhead measurements. Set `--seed`, `--repeats` and `--iterations` to reproduce an experiment. |
| `demo --output-dir DIRECTORY` | Create a new directory with the synthetic checkout recording, generated experiments and minimized fixture. |

In-process replay uses the host's permissions. Add `--isolated` to replay with Linux worker restrictions, and set `--agent-root` to a narrow import directory. Configure per-case budgets with `--timeout`, `--memory-mib` and `--disk-mib`. Minimize uses restricted workers by default. The `--process-only` compatibility mode uses the host user's filesystem and network authority.

Use `--redact-key FIELD` during generation, minimization and export to keep selected fields out of new fixtures. Review all exported payloads before sharing. New artifact paths must be unused.

See the [incident workflow](chaos-experiments.md), [Python API](api.md), [worker trust model](threat-model.md) and [benchmark methodology](../benchmarks/README.md).
