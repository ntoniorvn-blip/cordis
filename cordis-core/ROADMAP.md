# Cordis Roadmap

Cordis is being built from the inside out. Each layer must be useful and
testable before the next layer is added.

## v0.1 — Core + Runtime + Local Bridge

The first release proves two connected claims:

> Evidence from one task can change the Cognitive IR of a later task without
> retraining or binding Cordis to a model, planner, or agent framework.

> A host can turn that IR into a compact model context and a deterministic
> control mode without adding a planner or another model call.

Included:

- structured Task input;
- Preflight and Cognitive IR output;
- evidence-bound terminal feedback;
- prediction difference and transparent attribution;
- episodic memory retrieval;
- repeated-evidence World Patterns;
- strategy outcomes, calibration, and normalized strategy entropy;
- persistent JSON state and observable status;
- pure Python package with no runtime dependencies.

The companion `cordis-runtime` package includes:

- a single host-facing `begin` entry point with a structured Task Contract;
- task-local Focus State;
- L0 fast, L1 advisory, L2 high-intervention, and L3 takeover signals;
- a compact Prompt Adapter for a planner or main model;
- a code-based action drift check;
- terminal feedback delegation to Core.

The companion `cordis-memory` package includes:

- SQLite-backed workflow events, episodes, project/global knowledge, and patterns;
- project isolation and independently sourced pattern promotion;
- lightweight graph nodes and edges for task, event, tool, artifact, and host-defined relations;
- bounded, deduplicated cognition retrieval for Runtime.

The companion `cordis-bridge` package includes:

- a JSON-only CLI for `begin`, `query`, `observe`, `check-action`, `finish`,
  and `status`;
- an optional stdio MCP transport exposing the same contract;
- durable host Focus State for calls that arrive in separate processes.

Not included:

- natural-language task intake;
- model calls or natural-language understanding;
- planner, Socrates, or execution workflow;
- durable conversation memory or a workflow engine;
- actual takeover execution or tool permissions;
- model profiles and model-specific prompt adapters;
- attention-drift detection or personality policy;
- HTTP service, framework-specific adapters, RAG, or LoRA.

Release gate:

1. Core, Memory, Runtime, and Bridge all build as wheels.
2. All unit, negative-contract, and cross-process CLI tests pass.
3. A failed strategy changes the next Preflight output.
4. Contradictory or duplicate feedback cannot update state.
5. Core and Runtime import no model, agent, HTTP, or legacy MCOS/Hermes runtime.
6. Runtime output can be passed directly to a main model as compact context.
7. CLI can preserve an active task across processes and close the learning loop.

## v0.2 — Extended Runtime

The Runtime will make Core practical for real hosts while keeping Core pure.

Planned capabilities:

- natural-language Task Interpreter through an optional model plugin;
- durable Conversation and Workflow State;
- memory routing by session, project, knowledge, episode, and pattern;
- `cordis_query` with stable IDs, seen-item tracking, limits, and deduplication;
- Evidence Adapter for tests and tool results.

The Runtime will not require an LLM. It may call optional model plugins when a
task needs semantic classification, planning, or critique.

## v0.3 — Optional Cognitive Plugins

- `cordis-planner`: converts goals and Cognitive IR into executable plans;
- `cordis-socrates`: challenges assumptions when risk or uncertainty is high;
- model adapters: translate one Cognitive IR into model-specific instructions;
- host adapters: Codex, Hermes, CLI, and other agent environments;
- optional API transport for cross-process and cross-language use.

## Later — Consolidation and Adaptation

- confidence decay and pattern revalidation;
- durable knowledge with provenance and freshness;
- learned model capability profiles from observed outcomes;
- stable action principles and personality policy;
- selective trajectory export for evaluation or adapter training.

These features will be added only after the Runtime demonstrates measurable
improvement over Core alone.
