# Changelog

## Unreleased

- Renamed AgentBlackBox to Ghoststar. Existing recordings remain readable.

## 0.6.0rc1

- Add AgentBlackBox Studio, a standalone offline workstation with trace search, event inspection, sequence-aligned comparisons and benchmark exploration.
- Add an interactive checkout investigation using actual engine reports, fault reduction and an exportable regression fixture.
- Support ivory and graphite themes, resizable desktop panes, and keyboard navigation. Imported trace payload values stay out of the event model.

## 0.5.0rc1

- Add synchronous and asynchronous non-streaming OpenAI Responses, OpenAI Chat Completions and Anthropic Messages adapters.
- Add a unified CLI for inspection, replay, chaos generation, minimization, fixture export, benchmarking and the offline payment demo. Preserve the legacy inspection, scenario and chaos entry points.
- Include the synthetic benchmark runner in the installed package and report package version when running outside a tracked checkout.

## 0.4.0 development series

- Add durable async recording, MCP, authenticated traces and field redaction.
- Add restricted Linux replay workers with wall-time, address-space and scratch budgets.
- Add deterministic fault generation, failure minimization, a local HTML trace debugger and reproducible reliability measurements.
