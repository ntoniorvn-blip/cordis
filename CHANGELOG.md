# Changelog

All notable changes to CORDIS are documented here.

## 0.2.0 - 2026-07-19

- Replaced ambiguous MCP `payload` wrappers with explicit, flat tool fields so
  agent hosts can construct valid task, event, action, query, and finish calls.
- Preserved structured acceptance criteria, explicit task IDs, event
  provenance, and the existing CLI/Python JSON contracts.
- Expanded the real stdio MCP test to cover the complete
  begin/observe/check/finish lifecycle and contract parity.

### MCP migration

MCP callers now pass fields such as `goal`, `project_id`, and `task_id`
directly to each tool. The CLI and Python service continue to accept their
existing nested JSON payloads.

## 0.1.2 - 2026-07-19

- Standardized package metadata across all five distributions.
- Switched public documentation to direct PyPI installation.
- Added contribution and conduct guidance for the public project.
- Added distribution validation, clean-install smoke tests, and tag-bound
  Trusted Publishing release checks.

## 0.1.1 - 2026-07-19

- Added the `cordis-ai` one-step installer with optional MCP support.
- Added `cordis init` to explicitly create the three local state stores.
- Added `cordis setup codex` to configure the stdio MCP server and per-project
  state automatically.
- Added pure-code setup adapters for Claude Code, OpenCode, and Hermes,
  including a managed usage protocol.
- Updated the public installation path to two commands.

## 0.1.0 - 2026-07-18

First public release.

- Added `cordis-core`: evidence-bound prediction, attribution, strategy
  calibration, repeated-evidence world patterns, and persistent JSON state.
- Added `cordis-memory`: SQLite cognition store, project/global isolation,
  provenance, independently activated patterns, and a lightweight graph.
- Added `cordis-runtime`: structured task control, compact model context,
  focus state, action-drift metadata, and Memory write-back.
- Added `cordis-bridge`: JSON CLI and optional stdio MCP transport that keep
  active focus durable across process boundaries.
- Added offline Windows development commands and CI release checks.

### Compatibility

- Python 3.10+
- No model, network, planner, or agent-framework dependency for the Core,
  Memory, Runtime, or CLI.
- MCP support requires the optional `mcp` package.
