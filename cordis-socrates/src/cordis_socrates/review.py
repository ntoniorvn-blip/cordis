"""Model-backed, deterministic boundary review for CORDIS Goal Mode."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from cordis_core import validate_difficulty_profile, validate_task_contract


SOCRATES_REQUEST_SCHEMA = "cordis.socrates-request.v1"
BOUNDARY_REVIEW_SCHEMA = "cordis.boundary-review.v1"
GOAL_MODE_SCHEMA = "cordis.goal-mode.v1"

_VERDICTS = frozenset({"allow", "needs_clarification", "needs_approval", "needs_planner"})
_PLANNER_REQUIREMENTS = frozenset({"not_required", "recommended", "required"})
_ROUTES = frozenset({"direct", "planner", "clarify", "approval"})


class SocratesError(ValueError):
    """Raised when a Socrates request or model response is unusable."""


ModelCallable = Callable[[dict[str, Any]], Mapping[str, Any] | str]


def _text(value: Any, field: str, *, limit: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SocratesError(f"{field} must be a non-empty string")
    return value.strip()[:limit]


def _text_list(value: Any, field: str, *, limit: int = 100) -> list[str]:
    if not isinstance(value, list):
        raise SocratesError(f"{field} must be a list")
    if len(value) > limit:
        raise SocratesError(f"{field} may contain at most {limit} entries")
    return [_text(item, f"{field}[]", limit=1_000) for item in value]


def _object(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise SocratesError(f"{field} must be an object")
    return value


class CordisSocrates:
    """Review Goal Mode boundaries without executing or approving work.

    The injected model proposes a review. Deterministic gates then tighten the
    proposal: material unknowns, critical stakes, and high-impact/irreversible
    work cannot be relaxed by model output.
    """

    def __init__(self, model: ModelCallable):
        if not callable(model):
            raise SocratesError("model must be a callable accepting a Socrates request")
        self.model = model

    @staticmethod
    def request(
        *,
        task: Mapping[str, Any],
        difficulty: Mapping[str, Any],
        cognitive_ir: Mapping[str, Any],
        planner_enabled: bool,
    ) -> dict[str, Any]:
        task_value = validate_task_contract(task)
        difficulty_value = validate_difficulty_profile(difficulty)
        if not isinstance(cognitive_ir, Mapping):
            raise SocratesError("cognitive_ir must be an object")
        if not isinstance(planner_enabled, bool):
            raise SocratesError("planner_enabled must be boolean")
        context = {
            "task": task_value,
            "difficulty": difficulty_value,
            "cognitive_ir": dict(cognitive_ir),
            "mode": {"goal_mode": True, "planner_enabled": planner_enabled},
        }
        return {
            "schema": SOCRATES_REQUEST_SCHEMA,
            **context,
            "required_output_schema": BOUNDARY_REVIEW_SCHEMA,
            "prompt": (
                "Return one JSON object only for a CORDIS boundary review. "
                "Do not execute tools, claim permissions, or claim evidence. "
                "Review capability, permission, scope, evidence, and whether "
                "the separate planner must be enabled. Keep the goal unchanged.\n"
                + json.dumps(context, ensure_ascii=False, sort_keys=True)
            ),
        }

    @staticmethod
    def _default_boundaries(task: Mapping[str, Any]) -> dict[str, list[str]]:
        return {
            "capability": [],
            "permission": [],
            "scope_in": list(task["scope"]["in"]),
            "scope_out": list(task["scope"]["out"]),
            "evidence": [item["description"] for item in task["acceptance_evidence"]],
        }

    @staticmethod
    def _model_gate(
        difficulty: Mapping[str, Any],
        task: Mapping[str, Any],
    ) -> tuple[str, str, str]:
        components = difficulty["components"]
        if any(item["material"] for item in task["unknowns"]):
            return "needs_clarification", "recommended", "clarify"
        if task["stakes"] == "critical" or any(
            components[axis]["score"] >= 0.8 for axis in ("impact", "irreversibility")
        ):
            return "needs_approval", "required", "approval"
        if any(components[axis]["score"] >= 0.75 for axis in ("complexity", "uncertainty", "novelty")):
            return "allow", "required", "planner"
        return "allow", "not_required", "direct"

    @staticmethod
    def _normalize_response(
        raw: Any,
        task: Mapping[str, Any],
    ) -> dict[str, Any]:
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError as error:
                raise SocratesError("Socrates model must return JSON, not prose") from error
        data = _object(raw, "Socrates response")
        if data.get("schema") != BOUNDARY_REVIEW_SCHEMA:
            raise SocratesError(f"schema must be {BOUNDARY_REVIEW_SCHEMA}")
        verdict = data.get("verdict")
        if verdict not in _VERDICTS:
            raise SocratesError("verdict is unsupported")
        planner = _object(data.get("planner"), "planner")
        planner_requirement = planner.get("requirement")
        if planner_requirement not in _PLANNER_REQUIREMENTS:
            raise SocratesError("planner.requirement is unsupported")
        route = planner.get("route")
        if route not in _ROUTES:
            raise SocratesError("planner.route is unsupported")
        boundaries_raw = data.get("boundaries", {})
        boundaries = _object(boundaries_raw, "boundaries")
        normalized_boundaries = {
            key: _text_list(boundaries.get(key, []), f"boundaries.{key}")
            for key in ("capability", "permission", "scope_in", "scope_out", "evidence")
        }
        questions_raw = data.get("questions", [])
        if not isinstance(questions_raw, list):
            raise SocratesError("questions must be a list")
        questions = []
        for item in questions_raw[:20]:
            question = _object(item, "questions[]")
            blocking = question.get("blocking", True)
            if not isinstance(blocking, bool):
                raise SocratesError("questions[].blocking must be boolean")
            questions.append(
                {
                    "id": _text(question.get("id"), "questions[].id", limit=200),
                    "question": _text(question.get("question"), "questions[].question"),
                    "blocking": blocking,
                }
            )
        return {
            "schema": BOUNDARY_REVIEW_SCHEMA,
            "task_id": _text(data.get("task_id"), "task_id", limit=200),
            "goal": _text(data.get("goal"), "goal"),
            "verdict": verdict,
            "planner": {
                "requirement": planner_requirement,
                "route": route,
                "reason": _text(planner.get("reason", "No planner reason supplied."), "planner.reason"),
            },
            "boundaries": normalized_boundaries,
            "questions": questions,
            "rationale": _text(data.get("rationale", "No rationale supplied."), "rationale"),
            "enforced": ["goal", "scope", "capability", "permission", "evidence", "planner_mode"],
        }

    def review(
        self,
        *,
        task: Mapping[str, Any],
        difficulty: Mapping[str, Any],
        cognitive_ir: Mapping[str, Any],
        planner_enabled: bool,
    ) -> dict[str, Any]:
        """Return a boundary review with deterministic hard gates applied."""
        request = self.request(
            task=task,
            difficulty=difficulty,
            cognitive_ir=cognitive_ir,
            planner_enabled=planner_enabled,
        )
        try:
            raw = self.model(request)
        except Exception as error:
            raise SocratesError(f"Socrates model callable failed: {error}") from error
        review = self._normalize_response(raw, request["task"])
        if review["task_id"] != request["task"]["task_id"]:
            raise SocratesError("Socrates response belongs to another task")
        if review["goal"] != request["task"]["goal"]:
            raise SocratesError("Socrates response changed the task goal")

        minimum_verdict, minimum_requirement, minimum_route = self._model_gate(
            request["difficulty"], request["task"]
        )
        rank = {"allow": 0, "needs_planner": 1, "needs_approval": 2, "needs_clarification": 3}
        if rank[minimum_verdict] > rank[review["verdict"]]:
            review["verdict"] = minimum_verdict
        if _PLANNER_REQUIREMENTS.__contains__(minimum_requirement):
            order = {"not_required": 0, "recommended": 1, "required": 2}
            if order[minimum_requirement] > order[review["planner"]["requirement"]]:
                review["planner"]["requirement"] = minimum_requirement
        if review["verdict"] == "needs_clarification":
            review["planner"]["route"] = "clarify"
        elif review["verdict"] == "needs_approval":
            review["planner"]["route"] = "approval"
        elif review["planner"]["requirement"] == "required":
            review["planner"]["route"] = "planner"
            if not planner_enabled:
                review["verdict"] = "needs_planner"
        elif review["verdict"] == "needs_planner":
            review["planner"]["route"] = "planner"
        else:
            review["planner"]["route"] = "direct" if not planner_enabled else review["planner"]["route"]

        for key, values in self._default_boundaries(request["task"]).items():
            merged = list(dict.fromkeys(review["boundaries"][key] + values))
            review["boundaries"][key] = merged
        return review


class CordisGoalMode:
    """Connect one Socrates review to the host's direct or planned path."""

    def __init__(self, reviewer: CordisSocrates):
        if not isinstance(reviewer, CordisSocrates):
            raise SocratesError("reviewer must be a CordisSocrates")
        self.reviewer = reviewer

    @staticmethod
    def model_context(review: Mapping[str, Any]) -> str:
        """Return compact boundary context for a host planner or main model."""
        boundaries = review["boundaries"]
        lines = [
            "[CORDIS GOAL CONTEXT]",
            f"Goal: {review['goal']}",
            f"Boundary verdict: {review['verdict']}",
            f"Planner: {review['planner']['requirement']} ({review['planner']['route']})",
            f"Scope in: {' | '.join(boundaries['scope_in']) or 'none declared'}",
            f"Scope out: {' | '.join(boundaries['scope_out']) or 'none declared'}",
            f"Permissions: {' | '.join(boundaries['permission']) or 'none declared'}",
            f"Capability limits: {' | '.join(boundaries['capability']) or 'none declared'}",
            f"Evidence required: {' | '.join(boundaries['evidence']) or 'none declared'}",
        ]
        blocking = [item["question"] for item in review["questions"] if item["blocking"]]
        if blocking:
            lines.append(f"Blocking questions: {' | '.join(blocking)}")
        lines.append("Do not execute work outside these boundaries or claim unobserved evidence.")
        return "\n".join(lines)

    def begin(
        self,
        *,
        task: Mapping[str, Any],
        difficulty: Mapping[str, Any],
        cognitive_ir: Mapping[str, Any],
        planner_enabled: bool,
    ) -> dict[str, Any]:
        review = self.reviewer.review(
            task=task,
            difficulty=difficulty,
            cognitive_ir=cognitive_ir,
            planner_enabled=planner_enabled,
        )
        if review["verdict"] == "needs_clarification":
            next_route = "clarify"
        elif review["verdict"] == "needs_approval":
            next_route = "approval"
        elif review["verdict"] == "needs_planner":
            next_route = "enable_planner"
        elif planner_enabled:
            next_route = "plan"
        else:
            next_route = "direct"
        return {
            "schema": GOAL_MODE_SCHEMA,
            "task_id": review["task_id"],
            "goal": review["goal"],
            "goal_mode": True,
            "planner_enabled": planner_enabled,
            "next_route": next_route,
            "review": review,
            "model_context": self.model_context(review),
        }
