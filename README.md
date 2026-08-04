# CORDIS v0.5.0

Cordis is an early attempt to give AI agents something they usually lack: a
memory of what actually happened, a way to learn from evidence, and a chance
to approach the next task differently. It is small, model-independent, and
still very much a work in progress.

## What's new in v0.5

- **Pre-declared authorization**: every TaskContract can carry an
  authorization envelope (status, basis, network profile, allowed/denied
  actions). Core hard-gates high-impact or high-risk work until authorization
  is granted; it never infers authority from evidence.
- **Fast-path routing**: `cordis-planner` can resolve a turn without any model
  call (`direct` / `plan` / `approval` / `authorization_required`), so simple
  authorized work stays direct and complex work is forced into a plan.
- **Evidence-bound strategy library**: reference strategies can be registered
  as seeds with provenance; a deterministic promotion gate moves a seed to
  active only after repeated uncontradicted success and quarantines any
  strategy after repeated failure.
- **Local capability registry**: `cordis-capability` detects, registers, and
  requires local tools (path, version, verification) without installing
  anything or touching global configuration.

If the idea interests you, please try it and tell us where it breaks. Bug
reports, awkward edge cases, counterexamples, corrections, and entirely
different design ideas are all welcome. You do not need to arrive with a
finished solution; a clear account of what went wrong or what felt missing is
already useful. Cordis is being developed in the open, and thoughtful
disagreement is part of how we hope to make it better.

Under the hood, Cordis is composed of seven runtime packages and one lightweight
installer:

- `cordis-core`: persistent evidence-to-learning loop, pre-declared
  authorization gates, and the strategy seed/promotion library;
- `cordis-runtime`: structured host bridge, focus state, control mode, compact
  model context, lightweight drift signal, and durable workflow control.
- `cordis-planner`: optional provider-neutral proposal adapter that turns a
  host-supplied model response into validated PlanIR, plus a deterministic
  fast-path router; it never executes work.
- `cordis-socrates`: optional Goal Mode boundary reviewer. It can route a goal
  directly to the host model, require clarification/approval, or require the
  separate planner without executing tools or granting permissions.
- `cordis-bridge`: JSON CLI and optional MCP transport for real hosts.
- `cordis-capability`: local tool and capability registry (detect/register/require).
- `cordis-memory`: SQLite cognitive store for events, project/global knowledge,
  independently verified patterns, and relationship graph edges.
- `cordis-ai`: installs the complete runtime through one PyPI package.

```text
host or main model
    -> structured Task Contract
    -> cordis-runtime.begin + cordis-memory retrieval
    -> cordis-core.preflight
    -> compact model context + control signal
    -> host executes
    -> cordis-runtime.observe (for plan/tool/test/error events)
    -> cordis-runtime.finish
    -> cordis-core.feedback
    -> later task receives changed cognition

optional planning path
    -> cordis_workflow_begin (task contract + difficulty policy)
    -> optional planner proposes cordis.plan.v1
    -> cordis_workflow_submit_plan (Runtime validates and activates one step)
    -> host executes externally and submits cordis.step-result.v1
    -> Runtime advances / replans / blocks, then cordis_workflow_finish
    -> cordis-core.feedback changes later cognition
```

Cordis does not interpret arbitrary natural language by itself. In a tool-using
agent, the existing main model fills the Task Contract during its normal turn;
no extra model call is required. Goal Mode can optionally invoke
`cordis-socrates` through a host-supplied model callable. Its boundary review
either routes directly to the main model, asks for clarification/approval, or
requires the separate Planner. Tool execution, HTTP transport, parallel
scheduling, model routing, and model-specific adapters remain external.

See [cordis-core/ROADMAP.md](cordis-core/ROADMAP.md) for the implementation
roadmap and release boundary. See [docs/PRODUCT_ROADMAP.md](docs/PRODUCT_ROADMAP.md)
for the v0.5 -> v1.0 -> v2.0 product path and the Goal Mode/Plan Mode handoff.

## Join the conversation

Open an Issue if you find a bug, have a question, or want to challenge a design
decision. For larger ideas, feel free to describe the problem first before
writing code. We would especially like to hear about real host integrations,
learning loops that did not change later behavior, memory that became noisy or
repetitive, and places where the current abstractions simply do not fit.

## Install

Install the complete runtime from PyPI. It includes the optional Planner and
Socrates packages; the `mcp` extra enables the stdio MCP server used by Codex,
Claude Code, OpenCode, and Hermes:

```bash
python -m pip install "cordis-ai[mcp]"
cordis setup codex
```

Restart Codex after setup. CORDIS will then be available as a local MCP server,
with a separate `.cordis` state directory in each project. For CLI-only use,
install the base package with `python -m pip install cordis-ai`, then run
`cordis init`.

Other supported hosts use the same setup command:

```bash
cordis setup claude-code
cordis setup opencode
cordis setup hermes
# Or configure every supported host found on this machine:
cordis setup all
```

Setup installs both the MCP connection and a small managed usage protocol. It
keeps each host in its own writer-safe state directory while project knowledge
remains separated by `project_id`.

Check the current project's state:

```bash
cordis status
```

The JSON CLI is available after installation:

```bat
cordis begin task.json
cordis finish feedback.json
cordis status
```

MCP is an optional transport. Install `cordis-bridge[mcp]` when the host needs
the `cordis_*` MCP tools.

## Local development

The Windows development helper avoids global Python packages, online package
downloads, and PowerShell script-policy issues:

```bat
dev.cmd bootstrap
dev.cmd check
```

`bootstrap` creates `.venv` and installs the local packages without using
the network. `check` runs all standard-library unit tests and rebuilds the
wheels into `outputs\wheels` with the pip cache disabled. It now includes
`cordis-bridge`; its MCP transport remains optional because the base runtime
does not need a model, network, or MCP dependency.

## Releases

Each public release is built from its matching `vX.Y.Z` Git tag and published
through GitHub Actions using the `PYPI_API_TOKEN` repository secret, so every
package, including newly created projects, publishes automatically. A release
is accepted only after package metadata validation, source and wheel checks,
and a clean installation smoke test.
