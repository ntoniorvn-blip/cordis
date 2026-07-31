# CORDIS Product Roadmap

## Product direction

CORDIS is a model-independent cognitive control runtime for agent hosts. It
turns a task into a durable, evidence-bound loop:

```text
goal -> task state -> boundary -> plan -> host action -> evidence -> feedback -> later behavior
```

The host and its model supply language understanding and execution. CORDIS
supplies durable state, contracts, gates, and learning from observable
evidence.

## The stable handoff

`cordis.task.v1` is the handoff between language and control.

```text
Raw user request
  -> Host Task Adapter
  -> TaskContract
  -> Goal Mode / Plan Mode
```

The Task Adapter belongs to the host integration. It can be the host's main
model using a strict JSON contract, a UI form, or another provider-neutral
adapter. Planner does not receive raw language: it receives a validated
TaskContract, DifficultyProfile, Cognitive IR, and (when Goal Mode is active)
BoundaryReview.

## Goal Mode and Plan Mode

The two modes remain separate controls.

| Mode | Purpose | Output |
| --- | --- | --- |
| Goal Mode | Establish whether the agent understands the goal and may proceed. | TaskContract, BoundaryReview, compact host context, and a route. |
| Plan Mode | Turn a cleared task into a sequential, evidence-bound execution plan. | PlanIR or an explicit planner-failure route. |

Goal Mode calls Socrates when enabled. Socrates can route a task to
`clarify`, `approval`, `direct`, `plan`, or `enable_planner`.

Plan Mode consumes the completed TaskContract and optional BoundaryReview.
If planning fails, a Socrates review that marked planning as optional may
allow direct host execution; a task that requires planning remains blocked at
`repair_planner`.

## v0.4.0 — release in preparation

This release makes the control contracts complete and publishable:

- versioned TaskContract, DifficultyProfile, PlanIR, and StepResult;
- durable Runtime workflow with scope, approval, replan, and evidence gates;
- optional provider-neutral Planner;
- optional Socrates boundary review and Goal Mode routing;
- one explicit input from Socrates into Planner;
- local CLI/MCP workflow transports and release validation.

The v0.4 package boundary remains model-agnostic. A host chooses the model
callable and carries the resulting context into its normal agent turn.

## v1.0 — usable managed host loop

v1.0 is reached when one supported host, initially Codex, can use CORDIS as a
normal task lifecycle rather than a collection of manually called tools.

The user experience is:

```text
Turn Goal Mode on
  -> give a natural-language target
  -> host Task Adapter creates TaskContract
  -> Socrates establishes boundaries
  -> Planner runs only when enabled or required
  -> host executes within Runtime gates
  -> tools/tests/errors become evidence automatically
  -> CORDIS closes the task and changes the next relevant context
```

The v1.0 release gate is one real, end-to-end managed host session with
observable task start, tool/test events, planner failure handling, terminal
evidence, and a demonstrated later-task behavior change.

## v1.x — depth and portability

After the managed Codex loop is proven, CORDIS expands in focused layers:

- host adapters for Hermes, Claude Code, OpenCode, and a generic API host;
- model adapters that translate the same Cognitive IR into compact
  model-specific context;
- a separate `cordis-workflows` package with configurable presets such as
  fast coding, standard delivery, and high-intervention architecture work;
- observed model capability profiles and provider routing outside Core;
- memory consolidation from events into independently supported patterns and
  durable project knowledge;
- operational metrics for planner quality, route quality, evidence closure,
  latency, and cost.

## v2.0 — adaptive cognitive runtime

v2.0 is the point where CORDIS can coordinate multiple supported hosts and
models through one persistent cognitive state, choose model capabilities from
observed evidence, and improve its routing and policy through repeated,
measurable task outcomes.

Its release gate is not a larger feature list. It is demonstrated improvement
across a defined benchmark of long-running, tool-using tasks: better plan
admission, fewer repeated failure paths, stronger evidence closure, and
lower unnecessary model cost than the same hosts without CORDIS.
