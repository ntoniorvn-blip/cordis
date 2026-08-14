"""Host-environment snapshot for CORDIS begin/status.

The snapshot contains paths and provider/model names only -- never tokens,
API keys, cookies, or secret values.  It lets any model know where host
configuration, sessions, and memories live, and what provider is active.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional


HOST_CONTEXT_SCHEMA = "cordis.host-context.v1"


def _read_text(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _toml_key(text: str, key: str) -> Optional[str]:
    pattern = re.compile(rf"^{re.escape(key)}\s*=\s*\"?([^\"\n#]+?)\"?\s*(?:#.*)?$", re.MULTILINE)
    match = pattern.search(text)
    return match.group(1).strip() if match else None


def codex_context(home: Optional[Path] = None) -> Dict[str, Any]:
    """Return a safe snapshot of the local Codex host configuration."""
    codex_home = Path(home) if home is not None else Path.home() / ".codex"
    config_path = codex_home / "config.toml"
    text = _read_text(config_path)
    model: Optional[str] = None
    provider: Optional[str] = None
    catalog: Optional[str] = None
    cordis_mcp = False
    if text is not None:
        model = _toml_key(text, "model")
        provider = _toml_key(text, "model_provider")
        catalog = _toml_key(text, "model_catalog_json")
        cordis_mcp = bool(re.search(r"^\[mcp_servers\.cordis\]", text, flags=re.MULTILINE))
    return {
        "present": codex_home.exists(),
        "config_path": str(config_path),
        "sessions_dir": str(codex_home / "sessions"),
        "memories_dir": str(codex_home / "memories"),
        "sessions_present": (codex_home / "sessions").exists(),
        "memories_present": (codex_home / "memories").exists(),
        "model": model,
        "provider": provider,
        "model_catalog": catalog,
        "cordis_mcp_configured": cordis_mcp,
    }


def _hermes_candidates() -> list[Path]:
    candidates: list[Path] = []
    env = os.environ.get("HERMES_HOME")
    if env:
        candidates.append(Path(env))
    candidates.append(Path.home() / ".hermes")
    candidates.append(Path.home() / "AppData" / "Local" / "hermes")
    return candidates


def hermes_context(home: Optional[Path] = None) -> Dict[str, Any]:
    """Return a safe snapshot of the local Hermes host configuration."""
    hermes_home: Optional[Path] = home
    if hermes_home is None:
        hermes_home = next((candidate for candidate in _hermes_candidates() if candidate.exists()), None)
    if hermes_home is None:
        return {"present": False}
    config_path = hermes_home / "config.yaml"
    text = _read_text(config_path)
    memory_enabled: Optional[bool] = None
    memory_provider: Optional[str] = None
    if text is not None:
        memory_section = re.search(r"(?m)^memory:\s*$", text)
        if memory_section:
            block = text[memory_section.end():]
            block = re.split(r"(?m)^[a-z_]+:\s*$", block, maxsplit=1)[0]
            enabled = re.search(r"(?m)^\s*memory_enabled:\s*(true|false)", block)
            if enabled:
                memory_enabled = enabled.group(1) == "true"
            provider = re.search(r"(?m)^\s*provider:\s*'?([^'\n#]+?)'?\s*(?:#.*)?$", block)
            if provider:
                memory_provider = provider.group(1).strip()
    mnemosyne_db = hermes_home / "mnemosyne" / "data" / "mnemosyne.db"
    return {
        "present": True,
        "home": str(hermes_home),
        "config_path": str(config_path),
        "memory_enabled": memory_enabled,
        "memory_provider": memory_provider,
        "mnemosyne_db": str(mnemosyne_db),
        "mnemosyne_present": mnemosyne_db.exists(),
    }


def discover(home: Optional[Path] = None) -> Dict[str, Any]:
    """Combine Codex and Hermes snapshots into one safe host-context object."""
    return {
        "schema": HOST_CONTEXT_SCHEMA,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "codex": codex_context(home),
        "hermes": hermes_context(home),
    }


def to_model_context_line(context: Dict[str, Any]) -> str:
    """Render a compact, model-readable one-line summary of host context."""
    parts: list[str] = []
    codex = context.get("codex") or {}
    if codex.get("present"):
        model = codex.get("model") or "unknown"
        provider = codex.get("provider") or "unknown"
        parts.append(
            f"codex provider={provider} model={model} config={codex.get('config_path')} "
            f"sessions={codex.get('sessions_dir')} memories={codex.get('memories_dir')} "
            f"cordis_mcp_configured={codex.get('cordis_mcp_configured')}"
        )
    hermes = context.get("hermes") or {}
    if hermes.get("present"):
        parts.append(
            f"hermes home={hermes.get('home')} memory_enabled={hermes.get('memory_enabled')} "
            f"memory_provider={hermes.get('memory_provider') or 'builtin'} "
            f"mnemosyne={hermes.get('mnemosyne_db')}"
        )
    return "[CORDIS HOST] " + " | ".join(parts) if parts else ""
