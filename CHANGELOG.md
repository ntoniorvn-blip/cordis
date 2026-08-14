# Changelog

All notable changes to CORDIS are documented here.

## 0.6.0 - 2026-08-14

- Moved all runtime state (Core, Focus, Workflow) into a single SQLite
  database (`cordis-state.db`) with WAL + `BEGIN IMMEDIATE` transactions and
  merge-on-save, so concurrent host processes never lose each other's updates.
  Legacy JSON state files are migrated automatically and remain available via
  the new `cordis export` snapshots.
- Added `cordis ingest`: idempotent import of Codex curated memory files,
  Hermes Mnemosyne memory (direct SQLite read, including knowledge-graph
  triples), and bundled cross-provider seed knowledge into `cognition.db`.
- Added host-context injection: `cordis_begin` returns a safe host snapshot
  (config/sessions/memories paths, provider/model, CORDIS MCP status) and
  appends `[CORDIS HOST]` to the model context; `cordis status` reports it.
- Added automatic `memory_summary.md` increments on every `cordis_finish`.
- Added the `MemoryBackend` contract (record/remember/query/status/close) with
  the SQLite `CognitiveStore` as the default implementation; Runtime and Bridge
  now depend only on the contract.
- Documented the CORDIS² adapter for DeepSeek Harness (`dsh-cordis-loop`), a
  thin TypeScript plugin that translates harness events into the CORDIS loop
  without re-implementing any cognitive logic.
- 103 tests green across all packages.

## 0.5.1 - 2026-08-04

- Refreshed the root README for the v0.5 release: pre-declared authorization,
  fast-path routing, strategy seeds/promotion, and the capability registry are
  now documented, and the release section reflects token-based publishing.
  No runtime behavior changed.

## 0.5.0 - 2026-08-04

- Added pre-declared authorization to the TaskContract: status
  (pending/granted/denied), basis, network profile, and allowed/denied
  actions. Core Preflight now hard-gates high-impact or high-risk work until
  authorization is granted; it never infers authority from evidence.
- Added a deterministic fast-path router in `cordis-planner` that resolves a
  turn without a model call: direct for simple authorized work, plan for
  complex/uncertain/novel work, approval for critical/irreversible work, and
  blocked when authorization is missing.
- Added an evidence-bound strategy library: `seed_strategy()` registers
  versioned reference strategies with provenance, and a deterministic
  promotion gate moves a seed to active only after repeated uncontradicted
  success (3+ uses, 2+ successes, zero failures) and quarantines any strategy
  after 2 failures. Single-case success never promotes a seed.
- Added `cordis-capability`, a local tool and capability registry: register,
  detect, and require tools with paths, versions, and verification; it never
  installs tools or touches global configuration. Ships a JSON CLI and
  standard-library-only Python API.
- Runtime control mode now escalates to high-intervention when authorization
  is required, and compact model context carries an explicit authorization
  gate line.

## 0.4.0 - 2026-08-01

- Added `cordis-socrates`, an optional Goal Mode boundary-review plugin.
  It reviews task scope, capability, permissions, evidence, material
  unknowns, and whether the separate Planner must be enabled.
- Added deterministic hard gates around Socrates proposals: material unknowns
  require clarification; critical/high-impact work requires approval; and
  high-complexity, uncertainty, or novelty can require Planner mode.
- Added `CordisGoalMode`, which returns one bounded next route (`direct`,
  `plan`, `clarify`, `approval`, or `enable_planner`) plus compact context for
  the host's main model.
- Let `cordis-planner` accept a validated boundary review and carry it into
  its provider-neutral PlanIR proposal request.
- Added `CordisPlanMode`, which turns a missing or invalid planner response
  into an explicit `direct` fallback or `repair_planner` route according to
  the Socrates boundary review.
- Kept workflows, model/provider routing, tool execution, and permission
  enforcement outside Core. A host adapter remains responsible for invoking
  Goal Mode and acting on its route.

## 0.3.0 - 2026-07-20

- Added typed, versioned task, difficulty, PlanIR, and step-result contracts.
- Added deterministic six-axis difficulty routing with explicit critical-impact
  and irreversibility overrides.
- Added a durable workflow controller: task contract -> plan -> active step ->
  result -> replan/block/finish -> evidence-bound Core feedback.
- Added JSON CLI and optional MCP workflow lifecycle commands, including
  cross-process recovery of workflow state and host Focus.
- Added `cordis-planner`, an optional provider-neutral PlanIR proposal adapter.
  It accepts an injected model callable but has no provider SDK, execution, or
  approval authority.
- Kept Runtime as the state-transition authority: planner output must still
  satisfy scope, dependency, approval, sequential-path, and evidence gates.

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
