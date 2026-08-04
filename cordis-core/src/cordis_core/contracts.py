"""Versioned, provider-neutral workflow contracts for CORDIS.

These validators intentionally own no planning, execution, provider, or tool
integration.  They make the contracts that later workflow modules exchange
explicit before any model is allowed to propose a plan.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


TASK_CONTRACT_SCHEMA = "cordis.task.v1"
DIFFICULTY_PROFILE_SCHEMA = "cordis.difficulty.v1"
PLAN_SCHEMA = "cordis.plan.v1"
STEP_RESULT_SCHEMA = "cordis.step-result.v1"
AUTHORIZATION_SCHEMA = "cordis.authorization.v1"

CONTROL_MODES = frozenset({"fast", "advisory", "high_intervention", "takeover"})
STAKES = frozenset({"low", "medium", "high", "critical"})
ACTION_CLASSES = frozenset({"read", "research", "change", "verify"})
STEP_STATUSES = frozenset({"success", "partial", "failure", "blocked"})
AUTHORIZATION_STATUSES = frozenset({"pending", "granted", "denied"})
DIFFICULTY_AXES = (
    "complexity",
    "uncertainty",
    "impact",
    "irreversibility",
    "novelty",
    "evidence_deficit",
)
MODEL_REQUIREMENT_AXES = (
    "reasoning",
    "coding",
    "tool_use",
    "context_capacity",
    "review",
)


class WorkflowValidationError(ValueError):
    """Raised when a workflow contract is malformed or internally inconsistent."""


def _object(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise WorkflowValidationError(f"{field} must be an object")
    return value


def _text(value: Any, field: str, *, limit: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WorkflowValidationError(f"{field} must be a non-empty string")
    return value.strip()[:limit]


def _text_list(value: Any, field: str, *, limit: int = 100) -> list[str]:
    if not isinstance(value, list):
        raise WorkflowValidationError(f"{field} must be a list")
    if len(value) > limit:
        raise WorkflowValidationError(f"{field} may contain at most {limit} entries")
    return [_text(item, f"{field}[]") for item in value]


def _optional_text_list(value: Any, field: str, *, limit: int = 100) -> list[str]:
    if value is None:
        return []
    return _text_list(value, field, limit=limit)


def _schema(value: Mapping[str, Any], expected: str) -> None:
    if value.get("schema") != expected:
        raise WorkflowValidationError(f"schema must be {expected}")


def _score(value: Any, field: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise WorkflowValidationError(f"{field} must be a number between 0 and 1")
    result = float(value)
    if not 0.0 <= result <= 1.0:
        raise WorkflowValidationError(f"{field} must be a number between 0 and 1")
    return result


def _criteria(value: Any, field: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise WorkflowValidationError(f"{field} must be a non-empty list")
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(value, start=1):
        if isinstance(item, str):
            criterion_id = f"criterion-{index}"
            description = _text(item, f"{field}[]")
            required = True
        else:
            raw = _object(item, f"{field}[]")
            criterion_id = _text(raw.get("id"), f"{field}[].id", limit=200)
            description = _text(
                raw.get("description", raw.get("summary")), f"{field}[].description"
            )
            required = raw.get("required", True)
            if not isinstance(required, bool):
                raise WorkflowValidationError(f"{field}[].required must be boolean")
        if criterion_id in seen:
            raise WorkflowValidationError(f"{field} IDs must be unique")
        seen.add(criterion_id)
        result.append({"id": criterion_id, "description": description, "required": required})
    return result


def _scope(value: Any, field: str) -> dict[str, list[str]]:
    raw = _object(value, field)
    return {
        "in": _text_list(raw.get("in"), f"{field}.in"),
        "out": _text_list(raw.get("out"), f"{field}.out"),
    }


def _authorization(value: Any) -> dict[str, Any]:
    """Normalize a pre-declared authorization envelope.

    Authorization is declared before work starts: what the task may do,
    what it may not do, and whether a human granted it.  CORDIS never infers
    authority from evidence; it only enforces this declaration.
    """
    if value is None:
        value = {}
    raw = _object(value, "authorization")
    status = raw.get("status", "pending")
    if status not in AUTHORIZATION_STATUSES:
        raise WorkflowValidationError("authorization.status must be pending, granted, or denied")
    basis = raw.get("basis")
    if basis is None:
        basis = ""
    elif not isinstance(basis, str):
        raise WorkflowValidationError("authorization.basis must be a string when provided")
    network_profile = raw.get("network_profile", "offline")
    if not isinstance(network_profile, str) or not network_profile.strip():
        raise WorkflowValidationError("authorization.network_profile must be a non-empty string")
    return {
        "schema": AUTHORIZATION_SCHEMA,
        "status": status,
        "basis": basis.strip()[:1000] if basis else "",
        "network_profile": network_profile.strip()[:200],
        "allowed_actions": _text_list(raw.get("allowed_actions", []), "authorization.allowed_actions"),
        "denied_actions": _text_list(raw.get("denied_actions", []), "authorization.denied_actions"),
    }


def _facts(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise WorkflowValidationError("known_facts must be a list")
    result: list[dict[str, Any]] = []
    for item in value:
        raw = _object(item, "known_facts[]")
        result.append(
            {
                "claim": _text(raw.get("claim"), "known_facts[].claim"),
                "evidence_ids": _text_list(raw.get("evidence_ids"), "known_facts[].evidence_ids"),
            }
        )
    return result


def _unknowns(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise WorkflowValidationError("unknowns must be a list")
    result: list[dict[str, Any]] = []
    for item in value:
        raw = _object(item, "unknowns[]")
        material = raw.get("material", True)
        if not isinstance(material, bool):
            raise WorkflowValidationError("unknowns[].material must be boolean")
        result.append(
            {"question": _text(raw.get("question"), "unknowns[].question"), "material": material}
        )
    return result


def validate_task_contract(value: Any) -> dict[str, Any]:
    """Normalize one complete, evidence-bound task contract."""
    raw = _object(value, "task contract")
    _schema(raw, TASK_CONTRACT_SCHEMA)
    stakes = raw.get("stakes")
    if stakes not in STAKES:
        raise WorkflowValidationError("stakes must be low, medium, high, or critical")

    completeness = _object(raw.get("completeness", {"score": 1.0, "blocking_gaps": []}), "completeness")
    result = {
        "schema": TASK_CONTRACT_SCHEMA,
        "task_id": _text(raw.get("task_id"), "task_id", limit=200),
        "goal": _text(raw.get("goal"), "goal"),
        "project_id": _text(raw.get("project_id"), "project_id", limit=200),
        "domain": _text(raw.get("domain"), "domain", limit=100).lower(),
        "stakes": stakes,
        "stakeholders": _optional_text_list(raw.get("stakeholders"), "stakeholders"),
        "motivation": _text(raw.get("motivation", "unspecified"), "motivation"),
        "scope": _scope(raw.get("scope"), "scope"),
        "authorization": _authorization(raw.get("authorization")),
        "constraints": _text_list(raw.get("constraints"), "constraints"),
        "acceptance_evidence": _criteria(raw.get("acceptance_evidence"), "acceptance_evidence"),
        "known_facts": _facts(raw.get("known_facts")),
        "unknowns": _unknowns(raw.get("unknowns")),
        "completeness": {
            "score": _score(completeness.get("score"), "completeness.score"),
            "blocking_gaps": _optional_text_list(
                completeness.get("blocking_gaps"), "completeness.blocking_gaps"
            ),
        },
    }
    return result


def validate_difficulty_profile(value: Any) -> dict[str, Any]:
    """Normalize a six-axis, evidence-reasoned policy decision."""
    raw = _object(value, "difficulty profile")
    _schema(raw, DIFFICULTY_PROFILE_SCHEMA)
    components = _object(raw.get("components"), "components")
    if set(components) != set(DIFFICULTY_AXES):
        raise WorkflowValidationError("components must contain exactly the six CORDIS difficulty axes")

    normalized_components: dict[str, dict[str, Any]] = {}
    for axis in DIFFICULTY_AXES:
        component = _object(components[axis], f"components.{axis}")
        reasons = _text_list(component.get("reasons"), f"components.{axis}.reasons")
        normalized_components[axis] = {
            "score": _score(component.get("score"), f"components.{axis}.score"),
            "reasons": reasons,
        }
    control_mode = raw.get("control_mode")
    if control_mode not in CONTROL_MODES:
        raise WorkflowValidationError("control_mode must be a supported CORDIS control mode")
    override_reason = raw.get("override_reason")
    if override_reason is not None:
        override_reason = _text(override_reason, "override_reason")
    aggregate_score = raw.get("aggregate_score")
    if aggregate_score is not None:
        aggregate_score = _score(aggregate_score, "aggregate_score")
    return {
        "schema": DIFFICULTY_PROFILE_SCHEMA,
        "components": normalized_components,
        "control_mode": control_mode,
        "override_reason": override_reason,
        "aggregate_score": aggregate_score,
        "policy_reasons": _optional_text_list(raw.get("policy_reasons"), "policy_reasons"),
    }


def _method(value: Any, field: str) -> dict[str, Any]:
    raw = _object(value, field)
    return {
        "recommended": _text(raw.get("recommended"), f"{field}.recommended", limit=200),
        "alternatives": _optional_text_list(raw.get("alternatives"), f"{field}.alternatives"),
    }


def _tool_policy(value: Any, field: str) -> dict[str, list[str]]:
    raw = _object(value, field)
    recommended = _optional_text_list(raw.get("recommended"), f"{field}.recommended")
    allowed = _text_list(raw.get("allowed"), f"{field}.allowed")
    forbidden = _optional_text_list(raw.get("forbidden"), f"{field}.forbidden")
    if not set(recommended).issubset(allowed):
        raise WorkflowValidationError(f"{field}.recommended must be a subset of {field}.allowed")
    if set(allowed) & set(forbidden):
        raise WorkflowValidationError(f"{field}.allowed and {field}.forbidden may not overlap")
    return {"recommended": recommended, "allowed": allowed, "forbidden": forbidden}


def _model_requirements(value: Any, field: str) -> dict[str, float]:
    raw = _object(value, field)
    unknown = set(raw) - set(MODEL_REQUIREMENT_AXES)
    if unknown:
        raise WorkflowValidationError(f"{field} contains unsupported requirement axes")
    return {axis: _score(raw.get(axis, 0.0), f"{field}.{axis}") for axis in MODEL_REQUIREMENT_AXES}


def _step(value: Any) -> dict[str, Any]:
    raw = _object(value, "steps[]")
    action_class = raw.get("action_class")
    if action_class not in ACTION_CLASSES:
        raise WorkflowValidationError("steps[].action_class must be read, research, change, or verify")
    approval_required = raw.get("approval_required")
    if not isinstance(approval_required, bool):
        raise WorkflowValidationError("steps[].approval_required must be boolean")
    retry_limit = raw.get("retry_limit")
    if not isinstance(retry_limit, int) or isinstance(retry_limit, bool) or not 0 <= retry_limit <= 5:
        raise WorkflowValidationError("steps[].retry_limit must be an integer between 0 and 5")
    on_failure = raw.get("on_failure")
    if on_failure not in {"replan", "block", "finish"}:
        raise WorkflowValidationError("steps[].on_failure must be replan, block, or finish")
    return {
        "id": _text(raw.get("id"), "steps[].id", limit=200),
        "objective": _text(raw.get("objective"), "steps[].objective"),
        "depends_on": _text_list(raw.get("depends_on"), "steps[].depends_on"),
        "allowed_scope": _text_list(raw.get("allowed_scope"), "steps[].allowed_scope"),
        "action_class": action_class,
        "method": _method(raw.get("method"), "steps[].method"),
        "tool_policy": _tool_policy(raw.get("tool_policy"), "steps[].tool_policy"),
        "model_requirements": _model_requirements(
            raw.get("model_requirements"), "steps[].model_requirements"
        ),
        "required_evidence": _text_list(raw.get("required_evidence"), "steps[].required_evidence"),
        "approval_required": approval_required,
        "retry_limit": retry_limit,
        "stop_when": _text_list(raw.get("stop_when"), "steps[].stop_when"),
        "on_success": _text(raw.get("on_success"), "steps[].on_success", limit=200),
        "on_failure": on_failure,
    }


def _validate_dag(steps: Sequence[Mapping[str, Any]]) -> None:
    ids = [step["id"] for step in steps]
    if len(set(ids)) != len(ids):
        raise WorkflowValidationError("steps[].id values must be unique")
    known = set(ids)
    for step in steps:
        if step["id"] in step["depends_on"]:
            raise WorkflowValidationError("a step may not depend on itself")
        missing = set(step["depends_on"]) - known
        if missing:
            raise WorkflowValidationError("steps[].depends_on references an unknown step")
        if step["on_success"] not in known | {"finish", "replan"}:
            raise WorkflowValidationError("steps[].on_success references an unknown step")
        if step["on_success"] == step["id"]:
            raise WorkflowValidationError("steps[].on_success may not reference itself")

    visited: set[str] = set()
    visiting: set[str] = set()
    by_id = {step["id"]: step for step in steps}

    def visit(step_id: str) -> None:
        if step_id in visiting:
            raise WorkflowValidationError("PlanIR dependencies contain a cycle")
        if step_id in visited:
            return
        visiting.add(step_id)
        for dependency in by_id[step_id]["depends_on"]:
            visit(dependency)
        visiting.remove(step_id)
        visited.add(step_id)

    for step_id in ids:
        visit(step_id)


def validate_plan(value: Any) -> dict[str, Any]:
    """Normalize a dependency-checked, non-executable PlanIR."""
    raw = _object(value, "plan")
    _schema(raw, PLAN_SCHEMA)
    version = raw.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise WorkflowValidationError("version must be a positive integer")
    steps_raw = raw.get("steps")
    if not isinstance(steps_raw, list) or not steps_raw:
        raise WorkflowValidationError("steps must be a non-empty list")
    steps = [_step(step) for step in steps_raw]
    _validate_dag(steps)

    assumptions = raw.get("assumptions", [])
    if not isinstance(assumptions, list):
        raise WorkflowValidationError("assumptions must be a list")
    normalized_assumptions = []
    for assumption in assumptions:
        item = _object(assumption, "assumptions[]")
        normalized_assumptions.append(
            {
                "claim": _text(item.get("claim"), "assumptions[].claim"),
                "confidence_id": _text(item.get("confidence_id"), "assumptions[].confidence_id", limit=200),
            }
        )
    return {
        "schema": PLAN_SCHEMA,
        "plan_id": _text(raw.get("plan_id"), "plan_id", limit=200),
        "version": version,
        "task_id": _text(raw.get("task_id"), "task_id", limit=200),
        "workflow_id": _text(raw.get("workflow_id"), "workflow_id", limit=200),
        "goal": _text(raw.get("goal"), "goal"),
        "assumptions": normalized_assumptions,
        "alternatives_considered": _optional_text_list(
            raw.get("alternatives_considered"), "alternatives_considered"
        ),
        "steps": steps,
        "completion_gate": _text_list(raw.get("completion_gate"), "completion_gate"),
    }


def _evidence(value: Any, field: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise WorkflowValidationError(f"{field} must be a non-empty list")
    result: list[dict[str, Any]] = []
    for item in value:
        raw = _object(item, f"{field}[]")
        passed = raw.get("passed")
        if not isinstance(passed, bool):
            raise WorkflowValidationError(f"{field}[].passed must be boolean")
        item = {
            "kind": _text(raw.get("kind"), f"{field}[].kind", limit=100),
            "summary": _text(raw.get("summary"), f"{field}[].summary"),
            "passed": passed,
        }
        acceptance_id = raw.get("acceptance_id")
        if acceptance_id is not None:
            item["acceptance_id"] = _text(
                acceptance_id, f"{field}[].acceptance_id", limit=200
            )
        result.append(item)
    return result


def validate_step_result(value: Any) -> dict[str, Any]:
    """Normalize evidence for one completed, partial, failed, or blocked step."""
    raw = _object(value, "step result")
    _schema(raw, STEP_RESULT_SCHEMA)
    version = raw.get("plan_version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise WorkflowValidationError("plan_version must be a positive integer")
    status = raw.get("status")
    if status not in STEP_STATUSES:
        raise WorkflowValidationError("status must be success, partial, failure, or blocked")
    errors = raw.get("errors", [])
    if not isinstance(errors, list):
        raise WorkflowValidationError("errors must be a list")
    normalized_errors = []
    for error in errors:
        item = _object(error, "errors[]")
        normalized_errors.append(
            {
                "kind": _text(item.get("kind"), "errors[].kind", limit=100),
                "summary": _text(item.get("summary"), "errors[].summary"),
            }
        )
    proposed_next = raw.get("proposed_next")
    if proposed_next is not None:
        proposed_next = _text(proposed_next, "proposed_next", limit=200)
    return {
        "schema": STEP_RESULT_SCHEMA,
        "task_id": _text(raw.get("task_id"), "task_id", limit=200),
        "plan_id": _text(raw.get("plan_id"), "plan_id", limit=200),
        "plan_version": version,
        "step_id": _text(raw.get("step_id"), "step_id", limit=200),
        "status": status,
        "actions": _optional_text_list(raw.get("actions"), "actions"),
        "observations": _optional_text_list(raw.get("observations"), "observations"),
        "artifacts": _optional_text_list(raw.get("artifacts"), "artifacts"),
        "evidence": _evidence(raw.get("evidence"), "evidence"),
        "errors": normalized_errors,
        "proposed_next": proposed_next,
    }
