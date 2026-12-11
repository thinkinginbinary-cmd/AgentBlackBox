# Recorded incidents as reliability experiments

The generator operates on one validated trace. Supply an expected final JSON output reviewed by a developer. All generated experiments test that same recovery invariant. If correct recovery changes the terminal output or calls another tool, edit that contract and add its allowed recovery calls. A divergent path is evidence of a contract mismatch and requires review.

    agentblackbox-chaos generate incident.jsonl --expect expected.json --seed 7 --budget 32 --max-faults 2 --non-repeatable charge --redact-key authorization --output cases.json
    agentblackbox-test cases.json --agent agents:recover --isolated --agent-root ./agents --redact-key authorization
    agentblackbox-chaos minimize cases.json --case 0-timeout --agent agents:recover --agent-root ./agents --redact-key authorization --output regression.json
    agentblackbox-test regression.json --agent agents:recover --isolated --agent-root ./agents --redact-key authorization

Use the actual case name from the report. Add `--integrity-key-file` during generation for authenticated recordings. The generator detaches inputs, masks configured fields and writes a new owner-only file. Review free text and provider payloads before sharing. The first case is the unmodified control. Existing schema 1 suites run as before. Suites using the optional `non_repeatable` assertion require this version of the runner.

## Method and acceptance criteria

- SHA-256 orders sites and mutation choices from an integer seed. Widths alternate, and singles visit distinct sites first. The budget caps emitted cases beyond the control. Combinations are lazy, span distinct boundaries and contain up to four faults. Materializing the returned suite uses space proportional to emitted cases times trace size.
- Timeout and rate-limit faults raise recorded failures. Malformed and empty responses substitute JSON values. Stale data reuses the most recent successful output for the same boundary name and canonical inputs, only when it differs. No timing, network or model interaction is required.
- The fixture checks exact call order, arguments and final output. For explicitly declared non-repeatable operations, repeating the same canonical inputs reports `unsafe_retry`; an off-script write reports `unexpected_side_effect`. These are attempts at wrapped boundaries. Keep identity fields outside the redaction set when distinct operations must stay distinguishable.
- Minimization first requires a passing control. It reruns candidates, restores recorded outcomes individually and tries to trim the unused suffix. It keeps the observed failure category and consumed count and reruns the final reproducer. The evaluation budget is a hard upper bound. The result is a local reduction under this signature, which can group distinct root causes.
- The generator tests sweep 100 seeded combinations of trace length, budget and width, checking distinctness, mutation bounds and strict fixture validation. Regression tests cover stale eligibility, suppressed unsafe attempts, output mismatch, authenticated-trace semantics through the existing loader, and exclusive artifact creation.

## Related approaches

WireMock provides transport delays and corrupted HTTP responses. AgentBlackBox changes explicit boundary outcomes so experiments can run offline across protocols. [WireMock fault simulation](https://wiremock.org/docs/simulating-faults/)

Hypothesis documents shrinking and explicit reproducing examples. AgentBlackBox saves a plain fixture with a developer-supplied recovery contract. [Hypothesis API](https://hypothesis.readthedocs.io/en/latest/reference/api.html)

Schemathesis derives stateful API tests from service schemas. Here, the recording supplies the path and the operator declares which effects must not repeat. [Schemathesis](https://schemathesis.readthedocs.io/en/stable/)
