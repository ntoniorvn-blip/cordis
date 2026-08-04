"""Durable, deterministic workflow control for CORDIS.

This module deliberately does not interpret language, call a model, execute a
tool, or select a provider.  A host or optional planner may propose a
``cordis.plan.v1`` document, but this controller owns the state transition:

    task contract -> difficulty -> submitted plan -> active step -> result
    -> replan/block/finish -> evidence-bound Core feedback

That boundary keeps the LLM useful as a planner while keeping permission,
ordering, and closure deterministic and inspectable.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from cordis_core import (
    PLAN_SCHEMA,
    STEP_RESULT_SCHEMA,
    TASK_CONTRACT_SCHEMA,
    WorkflowValidationError,
    assess_difficulty,
    build_task_contract,
    validate_plan,
    validate_step_result,
)

from .runtime import CordisHostRuntime, RuntimeValidationError


WORKFLOW_STATE_SCHEMA = "cordis.workflow-state.v1"
WORKFLOW_RUNTIME_SCHEMA = "cordis.workflow-runtime.v1"


class WorkflowRuntimeError(RuntimeValidationError):
    """Raised when a workflow transition is invalid or unsafe."""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _text(value: Any, field: str, *, limit: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WorkflowRuntimeError(f"{field} must be a non-empty string")
    return value.strip()[:limit]


def _list(value: Any, field: str) -> list[Any]:
    if not isinstance(value, list):
        raise WorkflowRuntimeError(f"{field} must be a list")
    return value


class _JsonWorkflowStore:
    """Small atomic persistence store independent from Core's learning state."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    @staticmethod
    def initial() -> dict[str, Any]:
        now = _now()
        return {
            "schema": WORKFLOW_STATE_SCHEMA,
            "created_at": now,
            "updated_at": now,
            "workflows": {},
        }

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self.initial()
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise WorkflowRuntimeError(f"cannot load workflow state: {error}") from error
        if not isinstance(value, dict) or value.get("schema") != WORKFLOW_STATE_SCHEMA:
            raise WorkflowRuntimeError("workflow state has an unsupported schema")
        if not isinstance(value.get("workflows"), dict):
            raise WorkflowRuntimeError("workflow state workflows must be an object")
        return value

    def save(self, value: Mapping[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = dict(value)
        payload["updated_at"] = _now()
        descriptor, temporary = tempfile.mkstemp(
            prefix=".cordis-workflow-", suffix=".json", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, sort_keys=True, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


class CordisWorkflowRuntime:
    """Own workflow state while delegating cognition and learning to Runtime/Core."""

    def __init__(self, host: CordisHostRuntime, state_path: str | Path):
        if not isinstance(host, CordisHostRuntime):
            raise WorkflowRuntimeError("host must be a CordisHostRuntime")
        self.host = host
        self.store = _JsonWorkflowStore(state_path)
        self._lock = threading.RLock()
        self._state = self.store.load()

    def initialize(self) -> None:
        with self._lock:
            self._save()

    def _save(self) -> None:
        self.store.save(self._state)
        self._state = self.store.load()

    @staticmethod
    def _workflow_id(task_id: str) -> str:
        return f"workflow:{task_id}"

    @staticmethod
    def _required_acceptance(task: Mapping[str, Any]) -> set[str]:
        return {
            item["id"] for item in task["acceptance_evidence"] if item.get("required", True)
        }

    @staticmethod
    def _complete_steps(record: Mapping[str, Any]) -> set[str]:
        return {
            step_id
            for step_id, results in record["results"].items()
            if results and results[-1]["status"] == "success"
        }

    @staticmethod
    def _failed_attempts(record: Mapping[str, Any], step_id: str) -> int:
        return sum(1 for item in record["results"].get(step_id, []) if item["status"] != "success")

    def _record(self, workflow_id: str) -> dict[str, Any]:
        record = self._state["workflows"].get(workflow_id)
        if not isinstance(record, dict):
            raise WorkflowRuntimeError("unknown workflow_id")
        return record

    @staticmethod
    def _plan_step(record: Mapping[str, Any], step_id: str) -> dict[str, Any]:
        plan = record.get("plan")
        if not isinstance(plan, dict):
            raise WorkflowRuntimeError("workflow has no submitted plan")
        for step in plan["steps"]:
            if step["id"] == step_id:
                return step
        raise WorkflowRuntimeError("step_id is not part of the submitted plan")

    def _eligible_steps(self, record: Mapping[str, Any]) -> list[dict[str, Any]]:
        plan = record.get("plan")
        if not isinstance(plan, dict):
            return []
        completed = self._complete_steps(record)
        return [
            step
            for step in plan["steps"]
            if step["id"] not in completed and set(step["depends_on"]).issubset(completed)
        ]

    def _snapshot(self, record: Mapping[str, Any]) -> dict[str, Any]:
        current = record.get("current_step_id")
        current_step = self._plan_step(record, current) if current else None
        return {
            "schema": WORKFLOW_RUNTIME_SCHEMA,
            "workflow_id": record["workflow_id"],
            "task_id": record["task_id"],
            "status": record["status"],
            "control_mode": record["difficulty"]["control_mode"],
            "task": copy.deepcopy(record["task"]),
            "difficulty": copy.deepcopy(record["difficulty"]),
            "plan": copy.deepcopy(record.get("plan")),
            "current_step": copy.deepcopy(current_step),
            "eligible_step_ids": [step["id"] for step in self._eligible_steps(record)],
            "result_count": sum(len(results) for results in record["results"].values()),
            "terminal_feedback": copy.deepcopy(record.get("terminal_feedback")),
        }

    def export_state(self) -> dict[str, Any]:
        """Return a durable snapshot for bridge transports and diagnostics."""
        with self._lock:
            return copy.deepcopy(self._state)

    @staticmethod
    def _task_for_core(task: Mapping[str, Any], difficulty: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "task": {
                "id": task["task_id"],
                "goal": task["goal"],
                "project_id": task["project_id"],
                "domain": task["domain"],
                "stakes": task["stakes"],
                "strategy_id": "workflow_default",
            },
            "complexity": difficulty["components"]["complexity"]["score"],
            "constraints": task["constraints"],
            "acceptance_evidence": task["acceptance_evidence"],
            "unknowns": [item["question"] for item in task["unknowns"]],
            "current_step": task["goal"],
        }

    def begin(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Turn host task input into a durable, difficulty-routed workflow."""
        if not isinstance(payload, Mapping):
            raise WorkflowRuntimeError("workflow payload must be an object")
        task_id = _text(payload.get("task_id"), "task_id", limit=200)
        task = build_task_contract(
            payload,
            task_id=task_id,
            scope=payload.get("scope"),
            motivation=payload.get("motivation"),
            known_facts=payload.get("known_facts"),
            unknowns=payload.get("unknowns"),
        )
        difficulty = assess_difficulty(
            task,
            declared_complexity=float(payload.get("complexity", 0.5)),
            irreversibility=float(payload.get("irreversibility", 0.0)),
            novelty=float(payload.get("novelty", 0.5)),
            novelty_reason=payload.get("novelty_reason"),
        )
        workflow_id = self._workflow_id(task_id)
        with self._lock:
            if workflow_id in self._state["workflows"]:
                raise WorkflowRuntimeError("task_id already has a workflow; task IDs are immutable")
            core = self.host.begin(self._task_for_core(task, difficulty))
            if core["task_id"] != task_id:
                raise WorkflowRuntimeError("host runtime did not preserve the workflow task_id")
            record = {
                "workflow_id": workflow_id,
                "task_id": task_id,
                "created_at": _now(),
                "updated_at": _now(),
                "status": "awaiting_plan",
                "task": task,
                "difficulty": difficulty,
                "core": {
                    "task_id": core["task_id"],
                    "control": core["control"],
                    "cognitive_ir": core["cognitive_ir"],
                },
                "plan": None,
                "current_step_id": None,
                "approvals": [],
                "results": {},
                "terminal_feedback": None,
            }
            self._state["workflows"][workflow_id] = record
            self._save()
            return self._snapshot(record)

    @staticmethod
    def _status_for_step(step: Mapping[str, Any]) -> str:
        return "awaiting_approval" if step["approval_required"] else "active"

    @staticmethod
    def _validate_plan_against_task(
        plan: Mapping[str, Any], task: Mapping[str, Any], difficulty: Mapping[str, Any]
    ) -> None:
        if plan["task_id"] != task["task_id"]:
            raise WorkflowRuntimeError("plan.task_id must match the workflow task_id")
        if plan["goal"] != task["goal"]:
            raise WorkflowRuntimeError("plan.goal must exactly match the task goal")
        allowed = set(task["scope"]["in"])
        forbidden = set(task["scope"]["out"])
        for step in plan["steps"]:
            step_scope = set(step["allowed_scope"])
            if not step_scope.issubset(allowed):
                raise WorkflowRuntimeError("plan step allowed_scope exceeds task scope.in")
            if step_scope & forbidden:
                raise WorkflowRuntimeError("plan step allowed_scope overlaps task scope.out")
            if difficulty["control_mode"] in {"high_intervention", "takeover"} and step["action_class"] == "change":
                if not step["approval_required"]:
                    raise WorkflowRuntimeError("high-risk change steps require approval")
            if difficulty["control_mode"] == "takeover":
                changing = [step for step in plan["steps"] if step["action_class"] == "change"]
                if changing:
                    raise WorkflowRuntimeError("takeover workflows may not include change steps in the minimum runtime")

        # The minimum runtime deliberately controls one executable thread. The plan contract
        # can express a DAG for future schedulers, but accepting forks here
        # would falsely suggest that this minimal controller executes them.
        roots = [step for step in plan["steps"] if not step["depends_on"]]
        if len(roots) != 1:
            raise WorkflowRuntimeError("the minimum runtime requires exactly one root plan step")
        incoming: dict[str, list[dict[str, Any]]] = {step["id"]: [] for step in plan["steps"]}
        for step in plan["steps"]:
            successor = step["on_success"]
            if successor not in {"finish", "replan"}:
                incoming[successor].append(step)
        for step in plan["steps"]:
            if step is roots[0]:
                continue
            parents = incoming[step["id"]]
            if len(parents) != 1 or step["depends_on"] != [parents[0]["id"]]:
                raise WorkflowRuntimeError(
                    "the minimum runtime requires a single sequential success path"
                )

    def submit_plan(self, workflow_id: str, plan_payload: Mapping[str, Any]) -> dict[str, Any]:
        """Accept a validated PlanIR from a host or optional planner plugin."""
        plan = validate_plan(plan_payload)
        with self._lock:
            record = self._record(workflow_id)
            if record["status"] != "awaiting_plan":
                raise WorkflowRuntimeError("a plan may only be submitted while awaiting_plan")
            self._validate_plan_against_task(plan, record["task"], record["difficulty"])
            first = [step for step in plan["steps"] if not step["depends_on"]]
            record["plan"] = plan
            record["status"] = self._status_for_step(first[0])
            record["current_step_id"] = first[0]["id"]
            record["updated_at"] = _now()
            self.host.observe(
                record["task_id"],
                {
                    "event_type": "plan_submitted",
                    "scope": "workflow",
                    "plan_id": plan["plan_id"],
                    "subject": plan["goal"],
                    "actual": f"Plan with {len(plan['steps'])} step(s) accepted.",
                    "expected": "a scope-safe, dependency-valid plan",
                },
            )
            self._save()
            return self._snapshot(record)

    def approve_step(
        self,
        workflow_id: str,
        step_id: str,
        *,
        approved_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Record explicit host approval before a gated step can advance."""
        step_id = _text(step_id, "step_id", limit=200)
        approved_by = _text(approved_by, "approved_by", limit=200)
        if reason is not None:
            reason = _text(reason, "reason")
        with self._lock:
            record = self._record(workflow_id)
            if record["status"] != "awaiting_approval" or record["current_step_id"] != step_id:
                raise WorkflowRuntimeError("only the current approval-gated step may be approved")
            step = self._plan_step(record, step_id)
            if not step["approval_required"]:
                raise WorkflowRuntimeError("current step does not require approval")
            approval = {"step_id": step_id, "approved_by": approved_by, "at": _now()}
            if reason is not None:
                approval["reason"] = reason
            record["approvals"].append(approval)
            record["status"] = "active"
            record["updated_at"] = _now()
            self.host.observe(
                record["task_id"],
                {
                    "event_type": "step_approved",
                    "scope": "workflow",
                    "plan_id": record["plan"]["plan_id"],
                    "step_id": step_id,
                    "subject": step["objective"],
                    "actual": reason or f"Approved by {approved_by}.",
                    "expected": "explicit approval before a gated step",
                },
            )
            self._save()
            return self._snapshot(record)

    @staticmethod
    def _result_evidence(step_result: Mapping[str, Any], step: Mapping[str, Any]) -> list[dict[str, Any]]:
        evidence = [dict(item) for item in step_result["evidence"]]
        required = set(step["required_evidence"])
        summaries = {item["summary"] for item in evidence if item["passed"]}
        missing = required - summaries
        if step_result["status"] == "success" and missing:
            raise WorkflowRuntimeError("successful step result must prove every required step evidence item")
        return evidence

    @staticmethod
    def _derive_terminal_outcome(record: Mapping[str, Any]) -> str:
        statuses = [item["status"] for results in record["results"].values() for item in results]
        if record["status"] == "finished":
            return "success"
        if "partial" in statuses or record["status"] == "awaiting_replan":
            return "partial"
        return "failure"

    def submit_step_result(self, workflow_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Apply one result; no tool executes inside CORDIS."""
        result = validate_step_result(payload)
        with self._lock:
            record = self._record(workflow_id)
            if record["status"] != "active":
                raise WorkflowRuntimeError("workflow is not accepting step results")
            if result["task_id"] != record["task_id"]:
                raise WorkflowRuntimeError("step result task_id must match the workflow task_id")
            plan = record.get("plan")
            if not isinstance(plan, dict):
                raise WorkflowRuntimeError("workflow has no submitted plan")
            if result["plan_id"] != plan["plan_id"] or result["plan_version"] != plan["version"]:
                raise WorkflowRuntimeError("step result must target the active plan ID and version")
            if result["step_id"] != record["current_step_id"]:
                raise WorkflowRuntimeError("step result must target the current active step")
            step = self._plan_step(record, result["step_id"])
            dependencies = set(step["depends_on"])
            if not dependencies.issubset(self._complete_steps(record)):
                raise WorkflowRuntimeError("step dependencies are not complete")
            evidence = self._result_evidence(result, step)
            failure_attempts = self._failed_attempts(record, step["id"])
            record["results"].setdefault(step["id"], []).append(result)
            event_type = f"step_{result['status']}"
            self.host.observe(
                record["task_id"],
                {
                    "event_type": event_type,
                    "scope": "workflow",
                    "plan_id": plan["plan_id"],
                    "step_id": step["id"],
                    "subject": step["objective"],
                    "actual": "; ".join(result["observations"] or result["actions"] or [result["status"]]),
                    "expected": "; ".join(step["required_evidence"]),
                    "error_class": result["errors"][0]["kind"] if result["errors"] else None,
                },
            )
            if result["status"] == "failure" and failure_attempts < step["retry_limit"]:
                # A retry is an explicit same-step transition; later evidence
                # stays attached to the same step instead of masquerading as a
                # new plan.
                record["status"] = "active"
                record["current_step_id"] = step["id"]
            elif result["status"] == "success":
                successor = step["on_success"]
                if successor == "finish":
                    incomplete = {
                        item["id"] for item in plan["steps"]
                    } - self._complete_steps(record)
                    if incomplete:
                        raise WorkflowRuntimeError("plan requested finish before all steps completed")
                    record["status"] = "finished"
                    record["current_step_id"] = None
                elif successor == "replan":
                    record["status"] = "awaiting_replan"
                    record["current_step_id"] = None
                else:
                    next_step = self._plan_step(record, successor)
                    if not set(next_step["depends_on"]).issubset(self._complete_steps(record)):
                        raise WorkflowRuntimeError("successor dependencies are not complete")
                    record["current_step_id"] = successor
                    record["status"] = self._status_for_step(next_step)
            elif result["status"] in {"partial", "failure", "blocked"}:
                if step["on_failure"] == "replan":
                    record["status"] = "awaiting_replan"
                elif step["on_failure"] == "block":
                    record["status"] = "blocked"
                else:
                    record["status"] = "failed"
                record["current_step_id"] = None
            record["updated_at"] = _now()
            self._save()
            return self._snapshot(record)

    def replan(self, workflow_id: str, plan_payload: Mapping[str, Any]) -> dict[str, Any]:
        """Replace a plan only after a step explicitly requested replanning."""
        with self._lock:
            record = self._record(workflow_id)
            if record["status"] != "awaiting_replan":
                raise WorkflowRuntimeError("a replacement plan is only allowed after replan")
            plan = validate_plan(plan_payload)
            self._validate_plan_against_task(plan, record["task"], record["difficulty"])
            old = record["plan"]
            if plan["task_id"] != record["task_id"] or plan["version"] <= old["version"]:
                raise WorkflowRuntimeError("replacement plan must target the task and increase plan.version")
            roots = [step for step in plan["steps"] if not step["depends_on"]]
            record["plan"] = plan
            record["status"] = self._status_for_step(roots[0])
            record["current_step_id"] = roots[0]["id"]
            record["updated_at"] = _now()
            self.host.observe(
                record["task_id"],
                {
                    "event_type": "plan_replaced",
                    "scope": "workflow",
                    "plan_id": plan["plan_id"],
                    "subject": plan["goal"],
                    "actual": f"Plan version {plan['version']} replaced version {old['version']}.",
                    "expected": "a revised plan after observable evidence",
                },
            )
            self._save()
            return self._snapshot(record)

    def finish(self, workflow_id: str, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Close a terminal workflow through the Core evidence-learning loop."""
        with self._lock:
            record = self._record(workflow_id)
            if record.get("terminal_feedback") is not None:
                raise WorkflowRuntimeError("workflow feedback is already finalized")
            if record["status"] not in {"finished", "blocked", "failed", "awaiting_replan"}:
                raise WorkflowRuntimeError("workflow must reach a terminal or replan state before finish")
            requested = dict(payload or {})
            outcome = requested.get("outcome", self._derive_terminal_outcome(record))
            if outcome not in {"success", "partial", "failure"}:
                raise WorkflowRuntimeError("outcome must be success, partial, or failure")
            if record["status"] == "finished" and outcome != "success":
                raise WorkflowRuntimeError("a finished workflow must close with success")
            if record["status"] in {"blocked", "failed"} and outcome == "success":
                raise WorkflowRuntimeError("a blocked or failed workflow cannot close with success")
            evidence: list[dict[str, Any]] = []
            for results in record["results"].values():
                for result in results:
                    evidence.extend(result["evidence"])
            if not evidence:
                raise WorkflowRuntimeError("workflow cannot finish without step evidence")
            required = self._required_acceptance(record["task"])
            passed = [item for item in evidence if item["passed"]]
            if outcome == "success":
                summary = " ".join(item["summary"] for item in passed)
                for criterion in record["task"]["acceptance_evidence"]:
                    if criterion["id"] not in {item.get("acceptance_id") for item in evidence}:
                        evidence.append(
                            {
                                "kind": "workflow",
                                "summary": criterion["description"],
                                "passed": bool(criterion["description"] in summary),
                                "acceptance_id": criterion["id"],
                            }
                        )
                if not required.issubset({item.get("acceptance_id") for item in evidence if item["passed"]}):
                    raise WorkflowRuntimeError("workflow success does not prove every task acceptance criterion")
            elif outcome == "failure" and not any(not item["passed"] for item in evidence):
                evidence.append(
                    {
                        "kind": "workflow",
                        "summary": "workflow ended without all required step evidence",
                        "passed": False,
                    }
                )
            feedback = {
                "task_id": record["task_id"],
                "outcome": outcome,
                "evidence": evidence,
                "lesson": requested.get("lesson"),
                "attribution": requested.get("attribution"),
            }
            feedback = {key: value for key, value in feedback.items() if value is not None}
            learned = self.host.finish(feedback)
            record["terminal_feedback"] = learned
            record["status"] = "closed"
            record["updated_at"] = _now()
            self._save()
            return self._snapshot(record)

    def get(self, workflow_id: str) -> dict[str, Any]:
        with self._lock:
            return self._snapshot(self._record(workflow_id))

    def status(self) -> dict[str, Any]:
        with self._lock:
            counts: dict[str, int] = {}
            for record in self._state["workflows"].values():
                counts[record["status"]] = counts.get(record["status"], 0) + 1
            return {
                "schema": WORKFLOW_RUNTIME_SCHEMA,
                "workflow_count": len(self._state["workflows"]),
                "status_counts": counts,
            }
