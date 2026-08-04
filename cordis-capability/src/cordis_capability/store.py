"""Small JSON-backed registry of locally available tools and capabilities."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping


CAPABILITY_INDEX_SCHEMA = "cordis.capability-index.v1"
VALID_SCOPES = {"project", "global"}


class CapabilityError(ValueError):
    """Raised when a tool registration or requirement cannot be satisfied."""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _text(value: Any, field: str, *, limit: int = 1000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CapabilityError(f"{field} must be a non-empty string")
    return value.strip()[:limit]


def _text_list(value: Any, field: str, *, limit: int = 100) -> list[str]:
    if not isinstance(value, list):
        raise CapabilityError(f"{field} must be a list")
    return [_text(item, f"{field}[]", limit=500) for item in value[:limit]]


def _default_probe(name: str, spec: Mapping[str, Any]) -> dict[str, Any]:
    """Probe one tool with the standard library; never installs anything."""
    command = spec.get("command") or spec.get("path") or name
    if not isinstance(command, str) or not command.strip():
        return {"name": name, "available": False, "path": None, "version": "", "reason": "invalid_spec"}
    command = command.strip()
    if os.path.isabs(command):
        path = command if os.path.exists(command) else None
    else:
        path = shutil.which(command)
    if not path:
        return {"name": name, "available": False, "path": None, "version": "", "reason": "not_found_on_path"}
    version = ""
    flag = spec.get("version_flag", "--version")
    try:
        result = subprocess.run(
            [path, str(flag)],
            capture_output=True,
            text=True,
            timeout=5,
        )
        output = (result.stdout or result.stderr or "").strip()
        version = output.splitlines()[0][:200] if output else ""
    except Exception:
        version = ""
    return {
        "name": name,
        "available": True,
        "path": str(path),
        "version": version,
        "reason": "ok",
    }


class JsonStateStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self, default: Mapping[str, Any]) -> dict[str, Any]:
        if not self.path.exists():
            return dict(default)
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                value = json.load(handle)
        except (OSError, json.JSONDecodeError) as error:
            raise CapabilityError(f"cannot load capability index: {error}") from error
        if not isinstance(value, dict) or value.get("schema") != CAPABILITY_INDEX_SCHEMA:
            raise CapabilityError("capability index does not use cordis.capability-index.v1")
        return value

    def save(self, state: Mapping[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(
            prefix=".cordis-capability-", suffix=".json", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(state, handle, ensure_ascii=False, sort_keys=True, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, self.path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)


class CapabilityIndex:
    """Single source of truth for locally detected tools and capabilities."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._store = JsonStateStore(self.path)
        self._state = self._store.load(self._initial_state())
        self._ensure_shape()

    @staticmethod
    def _initial_state() -> dict[str, Any]:
        now = _now()
        return {
            "schema": CAPABILITY_INDEX_SCHEMA,
            "created_at": now,
            "updated_at": now,
            "tools": {},
        }

    def _ensure_shape(self) -> None:
        self._state.setdefault("tools", {})
        self._state.setdefault("created_at", _now())
        self._state.setdefault("updated_at", self._state.get("created_at", _now()))

    def _save(self) -> None:
        self._state["updated_at"] = _now()
        self._store.save(self._state)

    def register(
        self,
        name: str,
        *,
        path: str = "",
        version: str = "",
        verify_command: str | None = None,
        capabilities: list[str] | None = None,
        scope: str = "project",
    ) -> dict[str, Any]:
        """Declare one tool with explicit metadata.

        Registration is a declaration, not an installation.  ``available``
        reflects whether the declared path currently exists.
        """
        name = _text(name, "name", limit=200)
        if scope not in VALID_SCOPES:
            raise CapabilityError("scope must be project or global")
        declared_path = str(path or "").strip()[:2000]
        available = bool(declared_path and Path(declared_path).exists())
        with self._lock:
            entry = {
                "name": name,
                "scope": scope,
                "path": declared_path,
                "version": str(version or "").strip()[:200],
                "verify_command": str(verify_command or "").strip()[:2000] or None,
                "capabilities": _text_list(capabilities or [], "capabilities"),
                "available": available,
                "reason": "ok" if available else "declared_path_missing",
                "source": "declared",
                "last_verified_at": _now(),
            }
            self._state["tools"][name] = entry
            self._save()
            return dict(entry)

    def detect(
        self,
        candidates: Mapping[str, Mapping[str, Any]] | None = None,
        *,
        probe: Callable[[str, Mapping[str, Any]], dict[str, Any]] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Probe candidate tools and persist observed availability.

        ``probe`` is injectable for deterministic tests; the default probe only
        checks the executable path and a version flag.  Nothing is installed.
        """
        probe = probe or _default_probe
        candidates = candidates or {}
        results: dict[str, dict[str, Any]] = {}
        with self._lock:
            for name, spec in candidates.items():
                if not isinstance(spec, Mapping):
                    raise CapabilityError("detect candidates must map tool names to objects")
                observed = probe(str(name), spec)
                existing = self._state["tools"].get(str(name), {})
                entry = {
                    "name": str(name),
                    "scope": str(existing.get("scope", "project")),
                    "path": observed.get("path") or existing.get("path", ""),
                    "version": str(observed.get("version") or existing.get("version", "")),
                    "verify_command": existing.get("verify_command"),
                    "capabilities": list(existing.get("capabilities", [])),
                    "available": bool(observed.get("available", False)),
                    "reason": str(observed.get("reason", "unknown")),
                    "source": "detected" if observed.get("available") else existing.get("source", "declared"),
                    "last_verified_at": _now(),
                }
                self._state["tools"][str(name)] = entry
                results[str(name)] = entry
            self._save()
        return results

    def status(self, name: str | None = None) -> dict[str, Any]:
        with self._lock:
            if name is not None:
                entry = self._state["tools"].get(name)
                if entry is None:
                    raise CapabilityError(f"unknown tool: {name}")
                return {"schema": CAPABILITY_INDEX_SCHEMA, "tool": dict(entry)}
            return {
                "schema": CAPABILITY_INDEX_SCHEMA,
                "updated_at": self._state["updated_at"],
                "tools": {key: dict(value) for key, value in self._state["tools"].items()},
            }

    def is_available(self, name: str) -> bool:
        with self._lock:
            entry = self._state["tools"].get(name)
            return bool(entry and entry.get("available"))

    def require(self, name: str) -> dict[str, Any]:
        with self._lock:
            entry = self._state["tools"].get(name)
            if entry is None:
                raise CapabilityError(f"required tool is not registered: {name}")
            if not entry.get("available"):
                raise CapabilityError(
                    f"required tool is unavailable: {name} (reason: {entry.get('reason', 'unknown')})"
                )
            return dict(entry)
