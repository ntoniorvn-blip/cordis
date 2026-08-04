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

## v0.3 - Workflow Runtime

The Runtime makes Core practical for real hosts while keeping Core pure.

Included capabilities:

- versioned task, six-axis difficulty, PlanIR, and step-result contracts;
- durable task -> plan -> active step -> result -> feedback workflow state;
- deterministic fast/advisory/high-intervention/takeover policy;
- explicit scope, dependency, approval, replan, and evidence gates;
- CLI and MCP workflow lifecycle transports;
- an optional provider-neutral `cordis-planner` package that can propose JSON
  PlanIR through an injected model callable.

The Runtime never requires an LLM. It does not parse arbitrary language,
execute tools, choose a model, or run a planner itself. A planner is a proposal
plugin; Runtime remains the authority that admits plans and transitions steps.

## v0.4 - Optional Cognitive Plugins

- `cordis-socrates`: an optional Goal Mode boundary reviewer that challenges
  assumptions and returns a route for clarification, approval, direct work,
  or the separate Planner;
- deterministic hard gates so high-impact, materially unknown, or highly
  complex work cannot silently bypass review or a required plan;
- Goal Mode context that a host passes into its main model, and a boundary
  review input that the optional Planner carries into PlanIR.

Not included:

- automatic host invocation of Goal Mode;
- natural-language Task Interpreter through an optional model plugin;
- model/provider routing or model-specific prompt adapters;
- workflow presets, parallel scheduling, or execution authority.

## v0.5 - Host and Model Adapters

- host adapters: Codex, Hermes, CLI, and other agent environments;
- model adapters: translate one Cognitive IR and boundary review into
  model-specific instructions;
- optional API transport for cross-process and cross-language use;
- reusable workflow presets, after host lifecycle integration is observable.

## Later — Consolidation and Adaptation

- confidence decay and pattern revalidation;
- durable knowledge with provenance and freshness;
- learned model capability profiles from observed outcomes;
- stable action principles and personality policy;
- selective trajectory export for evaluation or adapter training.

These features will be added only after the Runtime demonstrates measurable
improvement over Core alone.
