"""Model-agnostic PlanIR proposal adapter.

The model is deliberately a callable dependency instead of an SDK client.  It
may be a hosted LLM, a local model, a test double, or a human-in-the-loop UI.
CORDIS Runtime still validates and controls the proposed plan.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from cordis_core import PLAN_SCHEMA, validate_difficulty_profile, validate_plan, validate_task_contract


PLANNER_REQUEST_SCHEMA = "cordis.planner-request.v1"
FAST_ROUTE_SCHEMA = "cordis.fast-route.v1"


class PlannerError(ValueError):
    """Raised when a planner callable returns unusable or unsafe PlanIR."""


ModelCallable = Callable[[dict[str, Any]], Mapping[str, Any] | str]


class CordisPlanner:
    """Build a compact planning request and reject non-PlanIR model output."""

    def __init__(self, model: ModelCallable):
        if not callable(model):
            raise PlannerError("model must be a callable accepting a planner request")
        self.model = model

    @staticmethod
    def request(
        *,
        workflow_id: str,
        task: Mapping[str, Any],
        difficulty: Mapping[str, Any],
        cognitive_ir: Mapping[str, Any],
        prior_results: list[Mapping[str, Any]] | None = None,
        boundary_review: Mapping[str, Any] | None = None,
        next_version: int = 1,
    ) -> dict[str, Any]:
        task_value = validate_task_contract(task)
        difficulty_value = validate_difficulty_profile(difficulty)
        if not isinstance(cognitive_ir, Mapping):
            raise PlannerError("cognitive_ir must be an object")
        if not isinstance(workflow_id, str) or not workflow_id.strip():
            raise PlannerError("workflow_id must be a non-empty string")
        if not isinstance(next_version, int) or isinstance(next_version, bool) or next_version < 1:
            raise PlannerError("next_version must be a positive integer")
        results = list(prior_results or [])
        if any(not isinstance(item, Mapping) for item in results):
            raise PlannerError("prior_results must contain only objects")
        if boundary_review is not None:
            if not isinstance(boundary_review, Mapping):
                raise PlannerError("boundary_review must be an object")
            if boundary_review.get("schema") != "cordis.boundary-review.v1":
                raise PlannerError("boundary_review must use cordis.boundary-review.v1")
            if boundary_review.get("task_id") != task_value["task_id"]:
                raise PlannerError("boundary_review must target the current task")
            if boundary_review.get("goal") != task_value["goal"]:
                raise PlannerError("boundary_review must preserve the task goal")
        return {
            "schema": PLANNER_REQUEST_SCHEMA,
            "workflow_id": workflow_id.strip(),
            "task": task_value,
            "difficulty": difficulty_value,
            "cognitive_ir": dict(cognitive_ir),
            "boundary_review": dict(boundary_review) if boundary_review is not None else None,
            "prior_results": [dict(item) for item in results[-20:]],
            "next_plan_version": next_version,
            "plan_contract": {
                "schema": PLAN_SCHEMA,
                "required": [
                    "plan_id",
                    "version",
                    "task_id",
                    "workflow_id",
                    "goal",
                    "steps",
                    "completion_gate",
                ],
                "constraints": [
                    "Return JSON only; do not execute tools.",
                    "Set task_id and goal exactly from task.",
                    "Keep every step allowed_scope inside task.scope.in.",
                    "Never include task.scope.out.",
                    "For high_intervention or takeover, set approval_required=true on every change step.",
                    "Use one sequential success path; the minimum CORDIS workflow runtime has no parallel scheduler.",
                    "Make required_evidence explicit and observable for every step.",
                    "If boundary_review is present, preserve its scope, permission, capability, and evidence boundaries.",
                ],
            },
            "prompt": CordisPlanner._prompt(
                task_value,
                difficulty_value,
                cognitive_ir,
                results,
                boundary_review,
                next_version,
            ),
        }

    @staticmethod
    def _prompt(
        task: Mapping[str, Any],
        difficulty: Mapping[str, Any],
        cognitive_ir: Mapping[str, Any],
        results: list[Mapping[str, Any]],
        boundary_review: Mapping[str, Any] | None,
        next_version: int,
    ) -> str:
        context = {
            "task": task,
            "difficulty": difficulty,
            "cognitive": cognitive_ir,
            "boundary_review": dict(boundary_review) if boundary_review is not None else None,
            "prior_results": results[-6:],
            "required_plan_schema": PLAN_SCHEMA,
            "next_plan_version": next_version,
        }
        return (
            "Return one JSON object only: a valid cordis.plan.v1 proposal. "
            "You are a planner, not an executor. Do not claim tools were run or "
            "that evidence exists. Respect scope, control mode, and all explicit "
            "constraints. Use a single sequential success path.\n"
            + json.dumps(context, ensure_ascii=False, sort_keys=True)
        )

    def propose(self, **kwargs: Any) -> dict[str, Any]:
        """Call the injected model and return only a validated PlanIR proposal."""
        request = self.request(**kwargs)
        try:
            raw = self.model(request)
        except Exception as error:  # Model/provider errors belong to the host's observation layer.
            raise PlannerError(f"planner model callable failed: {error}") from error
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError as error:
                raise PlannerError("planner model must return JSON PlanIR, not prose") from error
        if not isinstance(raw, Mapping):
            raise PlannerError("planner model must return a PlanIR object or JSON object string")
        try:
            plan = validate_plan(raw)
        except ValueError as error:
            raise PlannerError(f"planner model returned invalid PlanIR: {error}") from error
        if plan["workflow_id"] != request["workflow_id"]:
            raise PlannerError("planner model returned a plan for another workflow")
        if plan["task_id"] != request["task"]["task_id"]:
            raise PlannerError("planner model returned a plan for another task")
        if plan["goal"] != request["task"]["goal"]:
            raise PlannerError("planner model changed the task goal")
        if plan["version"] != request["next_plan_version"]:
            raise PlannerError("planner model returned an unexpected plan version")
        return plan

    @staticmethod
    def fast_route(
        *,
        task: Mapping[str, Any],
        difficulty: Mapping[str, Any],
        boundary_review: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Return a deterministic route without calling a model.

        The fast path keeps simple, authorized work direct; it forces a plan
        or approval for complex, uncertain, novel, or high-impact work, and it
        blocks work that has not been authorized.  It never executes anything.
        """
        task_value = validate_task_contract(task)
        difficulty_value = validate_difficulty_profile(difficulty)
        if boundary_review is not None and boundary_review.get("schema") != "cordis.boundary-review.v1":
            raise PlannerError("boundary_review must use cordis.boundary-review.v1")
        components = difficulty_value["components"]
        stakes = task_value["stakes"]
        authorization = task_value.get("authorization") or {}
        authorization_status = authorization.get("status", "pending")
        material_unknowns = any(item.get("material", True) for item in task_value.get("unknowns", []))
        high_impact = (
            components["impact"]["score"] >= 0.8 or components["irreversibility"]["score"] >= 0.8
        )
        high_complexity = max(
            components["complexity"]["score"],
            components["uncertainty"]["score"],
            components["novelty"]["score"],
        ) >= 0.75

        if authorization_status != "granted" and (stakes in {"high", "critical"} or high_impact):
            return {
                "schema": FAST_ROUTE_SCHEMA,
                "route": "authorization_required",
                "reason": "authorization is not granted for high-impact work",
                "execution_allowed": False,
                "planner_required": False,
            }
        if stakes == "critical" or high_impact:
            return {
                "schema": FAST_ROUTE_SCHEMA,
                "route": "approval",
                "reason": "critical or irreversible work requires human approval",
                "execution_allowed": False,
                "planner_required": True,
            }
        if high_complexity:
            return {
                "schema": FAST_ROUTE_SCHEMA,
                "route": "plan",
                "reason": "complex, uncertain, or novel work requires a validated plan",
                "execution_allowed": False,
                "planner_required": True,
            }
        if components["complexity"]["score"] <= 0.3 and stakes in {"low", "medium"} and not material_unknowns:
            return {
                "schema": FAST_ROUTE_SCHEMA,
                "route": "direct",
                "reason": "low complexity, bounded scope, and no material unknowns",
                "execution_allowed": True,
                "planner_required": False,
            }
        return {
            "schema": FAST_ROUTE_SCHEMA,
            "route": "plan",
            "reason": "default plan route for work that is not trivially direct",
            "execution_allowed": False,
            "planner_required": True,
        }
