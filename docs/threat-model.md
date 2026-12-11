# Replay trust boundaries

| Component | Trusted input and authority | Enforcement and residual risk |
| --- | --- | --- |
| Parent | Operator, agent reference, Python installation, selected import root, suite, integrity key | Validates fixtures and signatures before worker launch. Fixture preparation uses parent memory and disk. Treat fixture files and the signing key as confidential. |
| Restricted worker | Installed Linux kernel, Bubblewrap, libseccomp, Python and AgentBlackBox | Requires a private bounded tmpfs, Landlock and syscall filtering before agent import. The complete read-only agent root and runtime directories are visible. Use a narrow root. |
| Resource supervisor | Parent owns the wait status for the process-group leader | Holds the leader waitable through group cleanup, applies a wall deadline and caps the status pipe read. External child reapers invalidate the result. Process-only agents can leave the group. |
| Agent | Trusted to compute its own result | Wrapped boundaries replay offline. The agent controls its Python process and can falsify its own report. The restrictions reduce accidental effects and resource use. They do not establish trustworthy execution of adversarial code. |
| Artifact consumer | Local developer and CI | Traces and fixtures contain plaintext. Field redaction matches selected keys. Free text, names and user-provided expected outputs require review before sharing. |

Restricted workers get a per-process address-space ceiling, an aggregate scratch data-block quota and a file-length ceiling. Kernel metadata, parent memory, core collectors, and machine-wide resource contention have separate accounting. Workers set the hard core-file limit to zero. Administrators control host crash collectors. A reported resource failure describes the observed exception under an active budget. An unidentified crash stays a worker error.

The restricted profile requires Linux host support. Setup failures close the case before agent import. Process-only replay is an explicit opt-in for trusted code. Its descendants inherit per-process limits and share the caller's host access. In-process Python APIs run with the caller's permissions.
