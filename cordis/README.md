# cordis-ai

This is the one-step installer for [CORDIS](https://github.com/ntoniorvn-blip/cordis).

```bash
pip install --no-index --find-links . "cordis-ai[mcp]"
cordis setup codex
cordis status
```

Direct PyPI installation will be enabled after the first `cordis-ai` publish.

CORDIS also supports `cordis setup claude-code`, `cordis setup opencode`,
`cordis setup hermes`, and `cordis setup all`.

The distribution installs Cordis Core, Memory, Runtime, and Bridge together.
