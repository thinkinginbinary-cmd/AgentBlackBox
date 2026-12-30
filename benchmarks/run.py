"""Compatibility entry point for the offline reliability benchmark."""
from ghoststar._benchmark_cli import AGENTS, DEFECTS, corpus, main

if __name__ == "__main__":
    raise SystemExit(main())
