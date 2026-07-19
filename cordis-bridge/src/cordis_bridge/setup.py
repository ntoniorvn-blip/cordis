"""Explicit host setup helpers for CORDIS."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict


BEGIN_MARKER = "# BEGIN CORDIS MANAGED MCP"
END_MARKER = "# END CORDIS MANAGED MCP"
PROTOCOL_BEGIN = "<!-- BEGIN CORDIS MANAGED PROTOCOL -->"
PROTOCOL_END = "<!-- END CORDIS MANAGED PROTOCOL -->"
PROTOCOL = """<!-- BEGIN CORDIS MANAGED PROTOCOL -->
## CORDIS cognitive loop

Use the CORDIS MCP tools for substantive tasks that can produce observable work or reusable learning.

1. Before substantive work, extract the task goal and metadata from the user's current request, then call `cordis_begin` once. Pass the exposed fields directly; do not invent `payload` or `task` wrappers.
2. Call `cordis_observe` only for meaningful plans, tool results, tests, artifacts, or errors; do not log routine chatter.
3. Call `cordis_check_action` before destructive or potentially drifting actions.
4. Call `cordis_finish` exactly once with observable evidence and an honest outcome before declaring the task complete.
5. Skip the loop for greetings, casual conversation, and trivial read-only questions.
<!-- END CORDIS MANAGED PROTOCOL -->"""


class SetupError(ValueError):
    """Raised when automatic host configuration would be unsafe."""


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def codex_config_path() -> Path:
    root = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    return root / "config.toml"


def host_state_dir(host: str) -> Path:
    return (Path.home() / ".cordis" / "hosts" / host).resolve()


def _server_command(state_dir: Path) -> list[str]:
    return [sys.executable, "-m", "cordis_bridge.mcp_server", "--data-dir", str(state_dir)]


def _host_executable(name: str) -> str:
    candidates = [name]
    if os.name == "nt":
        candidates = [f"{name}.exe", f"{name}.cmd", f"{name}.bat", name]
    for candidate in candidates:
        found = shutil.which(candidate)
        if found and not found.lower().endswith(".ps1"):
            return found
    raise SetupError(f"{name} is not installed or is not available on PATH")


def _run(command: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        input=input_text,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )


def _install_protocol(path: Path) -> tuple[bool, str | None]:
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    original = path.read_text(encoding="utf-8") if path.exists() else ""
    if PROTOCOL_BEGIN in original:
        start = original.index(PROTOCOL_BEGIN)
        end_marker = original.find(PROTOCOL_END, start)
        if end_marker < 0:
            raise SetupError(f"{path} contains an incomplete CORDIS protocol block")
        end = end_marker + len(PROTOCOL_END)
        updated = original[:start] + PROTOCOL + original[end:]
    else:
        separator = "" if not original else ("\n" if original.endswith("\n") else "\n\n")
        updated = original + separator + PROTOCOL + "\n"
    changed = updated != original
    backup = None
    if changed and path.exists():
        backup_path = path.with_suffix(path.suffix + ".cordis-backup")
        shutil.copy2(path, backup_path)
        backup = str(backup_path)
    if changed:
        path.write_text(updated, encoding="utf-8")
    return changed, backup


def _protocol_path(host: str) -> Path:
    if host == "codex":
        root = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        override = root / "AGENTS.override.md"
        return override if override.exists() else root / "AGENTS.md"
    if host == "claude-code":
        return Path.home() / ".claude" / "CLAUDE.md"
    if host == "opencode":
        return Path.home() / ".config" / "opencode" / "AGENTS.md"
    if host == "hermes":
        return Path.home() / ".hermes" / "AGENTS.md"
    raise SetupError(f"unsupported host: {host}")


def _with_protocol(result: Dict[str, Any]) -> Dict[str, Any]:
    path = _protocol_path(result["host"])
    changed, backup = _install_protocol(path)
    result["protocol_path"] = str(path.resolve())
    result["protocol_changed"] = changed
    result["protocol_backup_path"] = backup
    return result


def _result(host: str, state_dir: Path, **values: Any) -> Dict[str, Any]:
    return {
        "host": host,
        "configured": True,
        "state_dir": str(state_dir),
        "state_policy": "one writer-safe state directory per host; projects remain isolated by project_id",
        **values,
    }


def setup_codex(config_path: str | Path | None = None, state_dir: str | Path | None = None) -> Dict[str, Any]:
    """Install a managed stdio MCP block in the user's Codex config."""
    path = Path(config_path) if config_path is not None else codex_config_path()
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    original = path.read_text(encoding="utf-8") if path.exists() else ""
    state = Path(state_dir).expanduser().resolve() if state_dir else host_state_dir("codex")

    if "[mcp_servers.cordis]" in original and BEGIN_MARKER not in original:
        raise SetupError(
            f"{path} already contains an unmanaged [mcp_servers.cordis] section; "
            "remove or rename it before running setup"
        )

    block = "\n".join(
        (
            BEGIN_MARKER,
            "[mcp_servers.cordis]",
            f"command = {_toml_string(sys.executable)}",
            f"args = [\"-m\", \"cordis_bridge.mcp_server\", \"--data-dir\", {_toml_string(str(state))}]",
            "startup_timeout_sec = 30",
            END_MARKER,
        )
    )

    if BEGIN_MARKER in original:
        start = original.index(BEGIN_MARKER)
        end_marker = original.find(END_MARKER, start)
        if end_marker < 0:
            raise SetupError(f"{path} contains an incomplete CORDIS managed block")
        end = end_marker + len(END_MARKER)
        updated = original[:start] + block + original[end:]
    else:
        separator = "" if not original else ("\n" if original.endswith("\n") else "\n\n")
        updated = original + separator + block + "\n"

    changed = updated != original
    backup = None
    if changed and path.exists():
        backup = path.with_suffix(path.suffix + ".cordis-backup")
        shutil.copy2(path, backup)
    if changed:
        path.write_text(updated, encoding="utf-8")

    return _with_protocol(_result(
        "codex",
        state,
        changed=changed,
        config_path=str(path),
        backup_path=str(backup) if backup else None,
        restart_required=True,
    ))


def setup_claude_code(state_dir: str | Path | None = None) -> Dict[str, Any]:
    state = Path(state_dir).expanduser().resolve() if state_dir else host_state_dir("claude-code")
    executable = _host_executable("claude")
    existing = _run([executable, "mcp", "get", "cordis"])
    if existing.returncode == 0:
        if str(state) not in existing.stdout or sys.executable not in existing.stdout:
            raise SetupError("Claude Code already has a different MCP server named cordis")
        return _with_protocol(_result("claude-code", state, changed=False, verified=True, restart_required=True))
    command = [executable, "mcp", "add", "--scope", "user", "cordis", "--", *_server_command(state)]
    added = _run(command)
    if added.returncode != 0:
        raise SetupError(f"Claude Code rejected CORDIS MCP setup: {(added.stderr or added.stdout).strip()}")
    verified = _run([executable, "mcp", "get", "cordis"])
    if verified.returncode != 0:
        raise SetupError("Claude Code saved CORDIS but could not verify the server")
    return _with_protocol(_result("claude-code", state, changed=True, verified=True, restart_required=True))


def setup_hermes(state_dir: str | Path | None = None) -> Dict[str, Any]:
    state = Path(state_dir).expanduser().resolve() if state_dir else host_state_dir("hermes")
    executable = _host_executable("hermes")
    existing = _run([executable, "mcp", "test", "cordis"])
    if existing.returncode == 0 and "Connected" in existing.stdout:
        return _with_protocol(_result("hermes", state, changed=False, verified=True, restart_required=True))
    command = [
        executable,
        "mcp",
        "add",
        "cordis",
        "--command",
        sys.executable,
        "--args",
        "-m",
        "cordis_bridge.mcp_server",
        "--data-dir",
        str(state),
    ]
    added = _run(command, input_text="y\n")
    if added.returncode != 0 or "Saved 'cordis'" not in added.stdout:
        raise SetupError(f"Hermes rejected CORDIS MCP setup: {(added.stderr or added.stdout).strip()}")
    verified = _run([executable, "mcp", "test", "cordis"])
    if verified.returncode != 0:
        raise SetupError(f"Hermes saved CORDIS but connection verification failed: {verified.stdout.strip()}")
    return _with_protocol(_result("hermes", state, changed=True, verified=True, restart_required=True))


def opencode_config_path() -> Path:
    return (Path.home() / ".config" / "opencode" / "opencode.json").resolve()


def setup_opencode(
    config_path: str | Path | None = None, state_dir: str | Path | None = None
) -> Dict[str, Any]:
    path = Path(config_path).expanduser().resolve() if config_path else opencode_config_path()
    state = Path(state_dir).expanduser().resolve() if state_dir else host_state_dir("opencode")
    path.parent.mkdir(parents=True, exist_ok=True)
    original_text = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        config = json.loads(original_text) if original_text else {"$schema": "https://opencode.ai/config.json"}
    except json.JSONDecodeError as error:
        raise SetupError(f"{path} is not strict JSON; CORDIS will not rewrite JSONC automatically") from error
    if not isinstance(config, dict):
        raise SetupError(f"{path} must contain one JSON object")
    mcp = config.setdefault("mcp", {})
    if not isinstance(mcp, dict):
        raise SetupError(f"{path} field 'mcp' must be an object")
    desired = {"type": "local", "command": _server_command(state), "enabled": True, "timeout": 30000}
    existing = mcp.get("cordis")
    if existing is not None and existing != desired:
        raise SetupError(f"{path} already contains a different mcp.cordis configuration")
    mcp["cordis"] = desired
    updated = json.dumps(config, ensure_ascii=False, indent=2) + "\n"
    changed = updated != original_text
    backup = None
    if changed and path.exists():
        backup = path.with_suffix(path.suffix + ".cordis-backup")
        shutil.copy2(path, backup)
    if changed:
        path.write_text(updated, encoding="utf-8")
    return _with_protocol(_result(
        "opencode",
        state,
        changed=changed,
        verified=True,
        config_path=str(path),
        backup_path=str(backup) if backup else None,
        restart_required=True,
    ))
