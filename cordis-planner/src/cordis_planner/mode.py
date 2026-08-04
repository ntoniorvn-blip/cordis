"""Explicit provider-neutral Plan Mode outcomes for CORDIS hosts."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .planner import CordisPlanner, PlannerError


PLAN_MODE_SCHEMA = "cordis.plan-mode.v1"


class PlanModeError(PlannerError):
    """Raised when Goal Mode has not cleared the task for planning."""


class CordisPlanMode:
    """Turn a PlanIR attempt into an explicit route for the host.

    The class never executes a plan or changes Runtime state. It makes the
    proposal boundary inspectable: submit a valid plan, continue only with a
    Socrates-approved direct fallback, or repair the planner.
    """

    def __init__(self, planner: CordisPlanner):
        if not isinstance(planner, CordisPlanner):
            raise PlanModeError("planner must be a CordisPlanner")
        self.planner = planner

    @staticmethod
    def _review(
        boundary_review: Mapping[str, Any] | None,
        task: Mapping[str, Any],
    ) -> Mapping[str, Any] | None:
        if boundary_review is None:
            return None
        if not isinstance(boundary_review, Mapping):
            raise PlanModeError("boundary_review must be an object")
        if boundary_review.get("schema") != "cordis.boundary-review.v1":
            raise PlanModeError("boundary_review must use cordis.boundary-review.v1")
        if boundary_review.get("task_id") != task.get("task_id"):
            raise PlanModeError("boundary_review must target the current task")
        if boundary_review.get("goal") != task.get("goal"):
            raise PlanModeError("boundary_review must preserve the current goal")
        if boundary_review.get("verdict") != "allow":
            raise PlanModeError("Goal Mode must resolve clarification and approval before planning")
        planner = boundary_review.get("planner")
        if not isinstance(planner, Mapping):
            raise PlanModeError("boundary_review.planner must be an object")
        if planner.get("requirement") not in {"not_required", "recommended", "required"}:
            raise PlanModeError("boundary_review planner requirement is unsupported")
        return boundary_review

    def propose(
        self,
        *,
        workflow_id: str,
        task: Mapping[str, Any],
        difficulty: Mapping[str, Any],
        cognitive_ir: Mapping[str, Any],
        boundary_review: Mapping[str, Any] | None = None,
        prior_results: list[Mapping[str, Any]] | None = None,
        next_version: int = 1,
    ) -> dict[str, Any]:
        """Return a plan-ready result or a safe, inspectable failure route."""
        review = self._review(boundary_review, task)
        try:
            plan = self.planner.propose(
                workflow_id=workflow_id,
                task=task,
                difficulty=difficulty,
                cognitive_ir=cognitive_ir,
                boundary_review=review,
                prior_results=prior_results,
                next_version=next_version,
            )
        except PlannerError as error:
            may_fall_back = bool(
                review is not None and review["planner"]["requirement"] != "required"
            )
            return {
                "schema": PLAN_MODE_SCHEMA,
                "status": "planner_failed",
                "next_route": "direct" if may_fall_back else "repair_planner",
                "execution_allowed": may_fall_back,
                "planner_error": str(error),
                "plan": None,
            }
        return {
            "schema": PLAN_MODE_SCHEMA,
            "status": "plan_ready",
            "next_route": "submit_plan",
            "execution_allowed": False,
            "planner_error": None,
            "plan": plan,
        }

    def fast(
        self,
        *,
        workflow_id: str,
        task: Mapping[str, Any],
        difficulty: Mapping[str, Any],
        boundary_review: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Resolve one turn with the deterministic fast path, no model call.

        Direct routes allow execution; authorization and approval routes block
        it; plan routes require a separate CordisPlanner proposal.
        """
        route = self.planner.fast_route(task=task, difficulty=difficulty, boundary_review=boundary_review)
        if route["route"] == "direct":
            return {
                "schema": PLAN_MODE_SCHEMA,
                "status": "fast_route",
                "next_route": "direct",
                "execution_allowed": True,
                "planner_error": None,
                "plan": None,
                "route": route,
            }
        if route["route"] == "authorization_required":
            return {
                "schema": PLAN_MODE_SCHEMA,
                "status": "blocked",
                "next_route": "authorization_required",
                "execution_allowed": False,
                "planner_error": route["reason"],
                "plan": None,
                "route": route,
            }
        if route["route"] == "approval":
            return {
                "schema": PLAN_MODE_SCHEMA,
                "status": "approval_required",
                "next_route": "approval",
                "execution_allowed": False,
                "planner_error": route["reason"],
                "plan": None,
                "route": route,
            }
        return {
            "schema": PLAN_MODE_SCHEMA,
            "status": "planner_required",
            "next_route": "plan",
            "execution_allowed": False,
            "planner_error": route["reason"],
            "plan": None,
            "route": route,
        }
