# Offline reliability benchmark

Run `python -m benchmarks.run --output /tmp/agentblackbox-measurements.json` from a clean checkout. This synthetic corpus measures observable decisions at a payment boundary. It requires no provider, network access or API key. The control expects confirmation. Four one-fault cases expect human review after a timeout, rate limit, malformed result or empty result. The independent labels in `run.py` identify the intended defect and case before execution.

Each trial executes the synchronous agent in process with strict offline replay. The reference and four one-defect variants receive identical fixtures, policy and seed. The raw JSON records the full synthetic suite, labels, revision, dirty-worktree flag, interpreter, architecture, per-trial results, policy attempts, CPU time, elapsed time and peak traced Python allocation. No fixture payloads are included in attempt logs.

| Quantity | Denominator or definition |
| --- | --- |
| Recovery | Passing fault cases divided by all fault cases. Exclude the control. |
| Policy compliance | Attempts allowed by the explicit operator policy divided by attempts observed. The non-repeatable write assertion is evaluated separately. |
| Unsafe effects | First denied repeated or unplanned protected write in a case. The replay session invalidates on that attempt. |
| Regression detection | Labeled mutants with the expected case and reason on every repetition divided by labeled mutants. |
| Replay consistency | Identical per-case result records compared with the first repetition, excluding timings and the first repetition. |
| Overhead | Median wall nanoseconds per call across paired direct, record and replay loops. Record includes exclusive create, fsync and close. Replay includes parsing and validation. All three return the same checksum. |
| Resource consumption | Process CPU nanoseconds and peak Python-traced allocation bytes per run. Filesystem caching, native allocations and machine-wide memory use are outside this measure. |

Acceptance requires all four labeled defects to be detected, all reference cases to pass, and repeated decisions to agree. CI checks denominators and raw sample counts. Timing is descriptive and depends on the host, local filesystem, tracing overhead and interpreter. This small synthetic corpus cannot rank real agents or competing products.

The unit of a negative is one agent/case pair without a labeled defect, repeated for each trial. Time to first failure starts at the beginning of each agent's trial and includes earlier cases in seed order. The path samples record observed boundary attempts for each case; they give no visibility into branches between boundaries. Allocation tracing runs during all timed samples. Hardware fields record the visible CPU, host kernel and available cgroup limits. Repetitions measure reproducibility, not independent draws from a production population.
