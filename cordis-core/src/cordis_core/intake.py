"""Pure-code construction of complete workflow task contracts."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .contracts import TASK_CONTRACT_SCHEMA, WorkflowValidationError, validate_task_contract


def build_task_contract(
    payload: Mapping[str, Any],
    *,
    task_id: str,
    scope: Mapping[str, Any] | None = None,
    motivation: str | None = None,
    known_facts: list[Mapping[str, Any]] | None = None,
    unknowns: list[Mapping[str, Any]] | None = None,
    authorization: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Convert the existing CORDIS task request shape into ``cordis.task.v1``.

    This is deliberately an adapter, not semantic intake: a later Socrates or
    model-backed component may improve scope and unknowns, but the current
    function creates a safe, inspectable baseline from the request the host
    already has.
    """
    if not isinstance(payload, Mapping):
        raise WorkflowValidationError("task payload must be an object")
    task = payload.get("task", payload)
    if not isinstance(task, Mapping):
        raise WorkflowValidationError("task payload.task must be an object")

    acceptance = payload.get("acceptance_evidence")
    if acceptance is None:
        acceptance = ["Task result is verified with observable evidence."]
    constraints = payload.get("constraints")
    if constraints is None:
        constraints = []
    return validate_task_contract(
        {
            "schema": TASK_CONTRACT_SCHEMA,
            "task_id": task_id,
            "goal": task.get("goal"),
            "project_id": task.get("project_id", "global"),
            "domain": task.get("domain", "general"),
            "stakes": task.get("stakes", "medium"),
            "stakeholders": task.get("stakeholders", []),
            "motivation": motivation or "Complete the requested task.",
            "scope": dict(scope) if scope is not None else {"in": [], "out": []},
            "authorization": dict(authorization) if authorization is not None else None,
            "constraints": constraints,
            "acceptance_evidence": acceptance,
            "known_facts": list(known_facts or []),
            "unknowns": list(unknowns or []),
            "completeness": {"score": 1.0, "blocking_gaps": []},
        }
    )
