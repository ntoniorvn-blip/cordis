"""Persistent host service shared by the CORDIS CLI and MCP transports."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping

from cordis_core import CordisRuntime
from cordis_memory import CognitiveStore
from cordis_runtime import CordisHostRuntime, CordisWorkflowRuntime


BRIDGE_SCHEMA = "cordis.bridge.v1"


class BridgeValidationError(ValueError):
    """Raised when a transport breaks the small Bridge request contract."""


def _object(value: Any, field: str = "payload") -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise BridgeValidationError(f"{field} must be an object")
    return value


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BridgeValidationError(f"{field} must be a non-empty string")
    return value.strip()


def _string_list(value: Any, field: str) -> tuple[str, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise BridgeValidationError(f"{field} must be a list of non-empty strings")
    return tuple(item.strip() for item in value)


class CordisService:
    """Persist host focus around the existing Core, Memory, and Runtime APIs.

    Core owns learning state in ``state.json`` and Memory owns graph state in
    ``cognition.db``.  The tiny ``focus.json`` file exists only because CLI
    and MCP calls can arrive in separate processes while Runtime focus is
    intentionally task-local and in-memory.
    """

    def __init__(self, data_dir: str | Path | None = None):
        self.data_dir = Path(data_dir or ".cordis").resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.focus_path = self.data_dir / "focus.json"
        self.core = CordisRuntime(self.data_dir / "state.json")
        self.memory = CognitiveStore(self.data_dir / "cognition.db")
        self.runtime = CordisHostRuntime(self.core, self.memory)
        self.workflow = CordisWorkflowRuntime(self.runtime, self.data_dir / "workflow.json")
        self._closed = False
        self._restore_focus()

    def close(self) -> None:
        if not self._closed:
            self.memory.close()
            self._closed = True

    def __enter__(self) -> "CordisService":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _restore_focus(self) -> None:
        if not self.focus_path.exists():
            return
        try:
            raw = json.loads(self.focus_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise BridgeValidationError("focus.json is unreadable; remove it only after resolving active tasks") from error
        if not isinstance(raw, dict) or raw.get("schema") != BRIDGE_SCHEMA or not isinstance(raw.get("tasks"), dict):
            raise BridgeValidationError("focus.json has an unsupported schema")
        tasks = raw["tasks"]
        if any(not isinstance(task_id, str) or not isinstance(focus, dict) for task_id, focus in tasks.items()):
            raise BridgeValidationError("focus.json contains invalid task focus")
        self.runtime.restore_focus(tasks)

    def _save_focus(self) -> None:
        payload = {
            "schema": BRIDGE_SCHEMA,
            "tasks": self.runtime.export_focus(),
        }
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.data_dir, prefix="focus-", suffix=".tmp", delete=False
        )
        try:
            json.dump(payload, handle, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(handle.name, self.focus_path)
        finally:
            if not handle.closed:
                handle.close()
            if os.path.exists(handle.name):
                os.unlink(handle.name)

    def initialize(self) -> None:
        """Materialize the three durable stores without inventing experience."""
        self.core.initialize()
        self._save_focus()
        self.workflow.initialize()

    @staticmethod
    def _result(value: Mapping[str, Any]) -> Dict[str, Any]:
        return {"schema": BRIDGE_SCHEMA, "result": dict(value)}

    def begin(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        result = self.runtime.begin(_object(payload))
        self._save_focus()
        return self._result(result)

    def query(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = _object(payload)
        task_id = _text(request.get("task_id"), "task_id")
        intent = _text(request.get("intent"), "intent")
        scopes = _string_list(request.get("scopes"), "scopes")
        kinds = _string_list(request.get("kinds"), "kinds")
        limit = request.get("limit", 3)
        if not isinstance(limit, int):
            raise BridgeValidationError("limit must be an integer")
        kwargs: Dict[str, Any] = {"intent": intent, "limit": limit}
        if scopes is not None:
            kwargs["scopes"] = scopes
        if kinds is not None:
            kwargs["kinds"] = kinds
        result = self.runtime.query(task_id, **kwargs)
        self._save_focus()
        return self._result(result)

    def observe(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = _object(payload)
        result = self.runtime.observe(
            _text(request.get("task_id"), "task_id"), _object(request.get("event"), "event")
        )
        return self._result(result)

    def check_action(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = _object(payload)
        result = self.runtime.check_action(
            _text(request.get("task_id"), "task_id"), _object(request.get("action"), "action")
        )
        return self._result(result)

    def finish(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        result = self.runtime.finish(_object(payload))
        self._save_focus()
        return self._result(result)

    def workflow_begin(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        result = self.workflow.begin(_object(payload))
        # Workflow begin also opens the underlying Runtime task.  Persist its
        # Focus immediately so a later CLI/MCP process can record the plan and
        # step evidence against that same Core task.
        self._save_focus()
        return self._result(result)

    def workflow_submit_plan(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = _object(payload)
        result = self.workflow.submit_plan(
            _text(request.get("workflow_id"), "workflow_id"),
            _object(request.get("plan"), "plan"),
        )
        return self._result(result)

    def workflow_submit_step_result(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = _object(payload)
        result = self.workflow.submit_step_result(
            _text(request.get("workflow_id"), "workflow_id"),
            _object(request.get("step_result"), "step_result"),
        )
        return self._result(result)

    def workflow_approve_step(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = _object(payload)
        result = self.workflow.approve_step(
            _text(request.get("workflow_id"), "workflow_id"),
            _text(request.get("step_id"), "step_id"),
            approved_by=_text(request.get("approved_by"), "approved_by"),
            reason=request.get("reason"),
        )
        return self._result(result)

    def workflow_replan(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = _object(payload)
        result = self.workflow.replan(
            _text(request.get("workflow_id"), "workflow_id"),
            _object(request.get("plan"), "plan"),
        )
        return self._result(result)

    def workflow_finish(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = _object(payload)
        feedback = request.get("feedback")
        if feedback is not None:
            feedback = _object(feedback, "feedback")
        result = self.workflow.finish(_text(request.get("workflow_id"), "workflow_id"), feedback)
        self._save_focus()
        return self._result(result)

    def workflow_get(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = _object(payload)
        return self._result(self.workflow.get(_text(request.get("workflow_id"), "workflow_id")))

    def status(self) -> Dict[str, Any]:
        return {
            "schema": BRIDGE_SCHEMA,
            "data_dir": str(self.data_dir),
            "active_task_count": len(self.runtime.export_focus()),
            "core": self.core.status(),
            "memory": self.memory.status(),
            "workflow": self.workflow.status(),
        }
