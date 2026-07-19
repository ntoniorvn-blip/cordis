# Cordis v0.1

Cordis is an early attempt to give AI agents something they usually lack: a
memory of what actually happened, a way to learn from evidence, and a chance
to approach the next task differently. It is small, model-independent, and
still very much a work in progress.

If the idea interests you, please try it and tell us where it breaks. Bug
reports, awkward edge cases, counterexamples, corrections, and entirely
different design ideas are all welcome. You do not need to arrive with a
finished solution; a clear account of what went wrong or what felt missing is
already useful. Cordis is being developed in the open, and thoughtful
disagreement is part of how we hope to make it better.

Cordis v0.1 is composed of four Python packages:

- `cordis-core`: persistent evidence-to-learning loop;
- `cordis-runtime`: structured host bridge, focus state, control mode, compact
  model context, and lightweight drift signal.
- `cordis-bridge`: JSON CLI and optional MCP transport for real hosts.
- `cordis-memory`: SQLite cognitive store for events, project/global knowledge,
  independently verified patterns, and relationship graph edges.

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
```

Cordis does not interpret arbitrary natural language in v0.1. In a tool-using
agent, the existing main model fills the Task Contract during its normal turn;
no extra model call is required. Planning, Socrates review, tool execution,
HTTP transport, and model-specific adapters remain optional future plugins.

See [cordis-core/ROADMAP.md](cordis-core/ROADMAP.md) for the implementation
roadmap and release boundary.

## Join the conversation

Open an Issue if you find a bug, have a question, or want to challenge a design
decision. For larger ideas, feel free to describe the problem first before
writing code. We would especially like to hear about real host integrations,
learning loops that did not change later behavior, memory that became noisy or
repetitive, and places where the current abstractions simply do not fit.

## Install

CORDIS v0.1 is a multi-package release. From a source checkout, install all
four packages together:

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install --no-cache-dir --no-index --no-deps --no-build-isolation ^
  cordis-core cordis-memory cordis-runtime cordis-bridge
```

For a wheel release, install the four artifacts together from the release
directory:

```bat
python -m pip install --no-index --find-links outputs\wheels ^
  cordis-core cordis-memory cordis-runtime cordis-bridge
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

`bootstrap` creates `.venv` and installs the four local packages without using
the network. `check` runs all standard-library unit tests and rebuilds the
wheels into `outputs\wheels` with the pip cache disabled. It now includes
`cordis-bridge`; its MCP transport remains optional because the base runtime
does not need a model, network, or MCP dependency.
