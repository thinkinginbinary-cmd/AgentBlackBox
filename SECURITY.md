# Security policy

Report suspected vulnerabilities privately to a repository maintainer through GitHub private vulnerability reporting if enabled, or through the maintainer's established private contact channel. Include the affected revision, platform, expected boundary and a minimal sanitized reproduction. Avoid posting credentials, production traces or sensitive reproductions in an issue.

During private release-candidate review, fixes target the current main branch. See the [threat model](docs/threat-model.md) for trusted code assumptions, worker setup and residual risks. Store traces as confidential data and keep signing keys outside agent import roots.
