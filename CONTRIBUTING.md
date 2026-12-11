# Contributing

Use Python 3.10 or newer. Run `python -m unittest discover -s tests -v` from the repository root. Run `python -m agentblackbox demo --output-dir NEW_DIRECTORY` when changing the CLI or scenario engine.

Keep changes reviewable, preserve existing trace and scenario compatibility, and test observable failures with synthetic data. Use the supported Linux worker setup for isolation tests and verify the required GitHub Actions matrix before merging. Keep provider calls offline in CI.

Document changes to commands, report formats and trust boundaries. Commit raw data and a reproducible command for new benchmark claims. Use private review channels for security reports and customer artifacts.
