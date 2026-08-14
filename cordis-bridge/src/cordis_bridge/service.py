"""Persistent host service shared by the CORDIS CLI and MCP transports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping

from cordis_core import CordisRuntime, SqliteStateStore
from cordis_memory import CognitiveStore
from cordis_runtime import CordisHostRuntime, CordisWorkflowRuntime

from .host_context import discover, to_model_context_line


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

    Core, Workflow, and Focus share one SQLite state database
    (``cordis-state.db``) whose WAL journal and merge-on-save transactions
    keep concurrent CLI/MCP processes safe; Memory owns graph state in
    ``cognition.db``.
    """

    def __init__(self, data_dir: str | Path | None = None):
        self.data_dir = Path(data_dir or ".cordis").resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_db = self.data_dir / "cordis-state.db"
        self._migrate_legacy_state_files()
        self.focus_store = SqliteStateStore(self.state_db, key="focus")
        self.core = CordisRuntime(self.state_db)
        self.memory = CognitiveStore(self.data_dir / "cognition.db")
        self.runtime = CordisHostRuntime(self.core, self.memory)
        self.workflow = CordisWorkflowRuntime(self.runtime, self.state_db)
        self._closed = False
        self._restore_focus()

    def close(self) -> None:
        if not self._closed:
            self.memory.close()
            self.focus_store.close()
            self.core.close()
            self.workflow.close()
            self._closed = True

    def __enter__(self) -> "CordisService":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _migrate_legacy_state_files(self) -> None:
        """One-time import of legacy state.json/focus.json/workflow.json files."""
        if self.state_db.exists():
            return
        legacy = {
            "core": self.data_dir / "state.json",
            "focus": self.data_dir / "focus.json",
            "workflow": self.data_dir / "workflow.json",
        }
        if not any(path.exists() for path in legacy.values()):
            return
        for key, path in legacy.items():
            if not path.exists():
                continue
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise BridgeValidationError(f"{path.name} is unreadable: {error}") from error
            if not isinstance(value, dict):
                raise BridgeValidationError(f"{path.name} must contain one JSON object")
            SqliteStateStore(self.state_db, key=key).save(value)

    def _restore_focus(self) -> None:
        raw = self.focus_store.load({"schema": BRIDGE_SCHEMA, "tasks": {}})
        if not isinstance(raw, dict) or raw.get("schema") != BRIDGE_SCHEMA or not isinstance(raw.get("tasks"), dict):
            raise BridgeValidationError("focus store has an unsupported schema")
        tasks = raw["tasks"]
        if any(not isinstance(task_id, str) or not isinstance(focus, dict) for task_id, focus in tasks.items()):
            raise BridgeValidationError("focus store contains invalid task focus")
        self.runtime.restore_focus(tasks)

    def _save_focus(self, removed: Iterable[str] = ()) -> None:
        """Persist focus as a union, while honoring tasks closed in this call.

        Plain document merging would resurrect a task that this process just
        closed, because the other process's snapshot still lists it.  ``removed``
        carries the explicit deletions from this call so concurrent services
        never lose each other's active tasks nor keep closed ones.
        """
        latest = self.focus_store.load({"schema": BRIDGE_SCHEMA, "tasks": {}})
        if not isinstance(latest.get("tasks"), dict):
            latest["tasks"] = {}
        for task_id in set(removed):
            latest["tasks"].pop(task_id, None)
        for task_id, focus in self.runtime.export_focus().items():
            latest["tasks"][task_id] = focus
        self.focus_store.save({"schema": BRIDGE_SCHEMA, "tasks": latest["tasks"]}, merge=False)

    def export(self, out_dir: str | Path | None = None) -> Dict[str, Any]:
        """Write human-readable JSON snapshots of the state database."""
        target = Path(out_dir or self.data_dir).resolve()
        target.mkdir(parents=True, exist_ok=True)
        files = {
            "state.json": SqliteStateStore(self.state_db, key="core").export_json(target / "state.json"),
            "focus.json": SqliteStateStore(self.state_db, key="focus").export_json(target / "focus.json"),
            "workflow.json": SqliteStateStore(self.state_db, key="workflow").export_json(target / "workflow.json"),
        }
        return {"schema": BRIDGE_SCHEMA, "exported": {key: str(path) for key, path in files.items()}}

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
        host_context = discover()
        result["host_context"] = host_context
        context_line = to_model_context_line(host_context)
        if context_line:
            result["model_context"] = result["model_context"] + "\n" + context_line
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
        request = _object(payload)
        task_id = _text(request.get("task_id"), "task_id")
        focus = self.runtime.export_focus().get(task_id) or {}
        before = set(self.runtime.export_focus())
        result = self.runtime.finish(request)
        summary_path = self._append_memory_summary(result, focus)
        if summary_path is not None:
            result["memory_summary_path"] = str(summary_path)
        self._save_focus(before - set(self.runtime.export_focus()))
        return self._result(result)

    def _append_memory_summary(
        self, result: Mapping[str, Any], focus: Mapping[str, Any]
    ) -> Path | None:
        """Append one structured increment to memory_summary.md (pure code)."""
        learning = result.get("learning") or {}
        event = learning.get("event") or {}
        outcome = event.get("outcome")
        if outcome is None:
            return None
        goal = focus.get("goal") or ""
        task_id = event.get("task_id") or ""
        lines = [
            "",
            f"## {event.get('at', '')} | {outcome} | {task_id}",
            f"- Goal: {goal}",
            f"- Outcome: {outcome} | score={event.get('outcome_score', '')} | difference={event.get('difference', '')}",
            f"- Attribution: {event.get('attribution', '')} ({event.get('attribution_source', '')})",
            f"- Lesson: {event.get('lesson') or '(none)'}",
        ]
        summary_path = self.data_dir / "memory_summary.md"
        with summary_path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
            handle.flush()
        return summary_path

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
        before = set(self.runtime.export_focus())
        result = self.workflow.finish(_text(request.get("workflow_id"), "workflow_id"), feedback)
        self._save_focus(before - set(self.runtime.export_focus()))
        return self._result(result)

    def workflow_get(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        request = _object(payload)
        return self._result(self.workflow.get(_text(request.get("workflow_id"), "workflow_id")))

    def status(self) -> Dict[str, Any]:
        return {
            "schema": BRIDGE_SCHEMA,
            "data_dir": str(self.data_dir),
            "state_db": str(self.state_db),
            "active_task_count": len(self.runtime.export_focus()),
            "core": self.core.status(),
            "memory": self.memory.status(),
            "workflow": self.workflow.status(),
            "host": discover(),
            "memory_summary_path": str(self.data_dir / "memory_summary.md"),
        }
