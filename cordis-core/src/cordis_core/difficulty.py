"""Deterministic six-axis difficulty assessment for CORDIS workflows."""

from __future__ import annotations

from typing import Any, Mapping

from .contracts import (
    CONTROL_MODES,
    DIFFICULTY_AXES,
    DIFFICULTY_PROFILE_SCHEMA,
    WorkflowValidationError,
    validate_difficulty_profile,
    validate_task_contract,
)


_STAKE_IMPACT = {"low": 0.2, "medium": 0.45, "high": 0.75, "critical": 1.0}
_WEIGHTS = {
    "complexity": 0.20,
    "uncertainty": 0.15,
    "impact": 0.25,
    "irreversibility": 0.20,
    "novelty": 0.10,
    "evidence_deficit": 0.10,
}


def _score(value: Any, field: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise WorkflowValidationError(f"{field} must be a number between 0 and 1")
    result = float(value)
    if not 0.0 <= result <= 1.0:
        raise WorkflowValidationError(f"{field} must be a number between 0 and 1")
    return result


def _component(score: float, reason: str) -> dict[str, Any]:
    return {"score": round(score, 3), "reasons": [reason]}


def assess_difficulty(
    task_contract: Mapping[str, Any],
    *,
    declared_complexity: float = 0.5,
    irreversibility: float = 0.0,
    novelty: float = 0.5,
    novelty_reason: str | None = None,
) -> dict[str, Any]:
    """Return an explainable control policy without calling a model.

    ``declared_complexity``, ``irreversibility``, and ``novelty`` are explicit
    host inputs.  Later retrieval and semantic assessment may supply stronger
    evidence, but this baseline always records why it chose a policy.
    """
    task = validate_task_contract(task_contract)
    complexity = _score(declared_complexity, "declared_complexity")
    irreversible_score = _score(irreversibility, "irreversibility")
    novelty_score = _score(novelty, "novelty")

    material_unknowns = sum(1 for item in task["unknowns"] if item["material"])
    uncertainty = min(1.0, 0.1 + 0.25 * material_unknowns)
    missing_facts = 0 if task["known_facts"] else 1
    blocking_gaps = len(task["completeness"]["blocking_gaps"])
    evidence_deficit = min(1.0, 0.1 + 0.35 * missing_facts + 0.2 * blocking_gaps)
    impact = _STAKE_IMPACT[task["stakes"]]
    components = {
        "complexity": _component(complexity, "host-declared complexity"),
        "uncertainty": _component(
            uncertainty,
            f"{material_unknowns} material unknown(s) in the task contract",
        ),
        "impact": _component(impact, f"stakes={task['stakes']}"),
        "irreversibility": _component(
            irreversible_score,
            "host-declared irreversible action exposure",
        ),
        "novelty": _component(novelty_score, novelty_reason or "host-declared novelty"),
        "evidence_deficit": _component(
            evidence_deficit,
            f"{missing_facts} missing-fact signal(s), {blocking_gaps} blocking gap(s)",
        ),
    }
    aggregate = sum(_WEIGHTS[axis] * components[axis]["score"] for axis in DIFFICULTY_AXES)

    policy_reasons: list[str] = []
    override_reason: str | None = None
    if impact >= 0.9 or irreversible_score >= 0.9:
        control_mode = "takeover"
        override_reason = "critical impact or irreversibility overrides aggregate difficulty"
        policy_reasons.append(override_reason)
    elif impact >= 0.7 or irreversible_score >= 0.7 or evidence_deficit >= 0.75:
        control_mode = "high_intervention"
        policy_reasons.append("high impact, irreversibility, or evidence deficit requires stronger gates")
    elif aggregate >= 0.35 or complexity >= 0.6 or material_unknowns > 0:
        control_mode = "advisory"
        policy_reasons.append("task benefits from explicit planning or cognitive context")
    else:
        control_mode = "fast"
        policy_reasons.append("low aggregate difficulty with no high-risk override")
    if control_mode not in CONTROL_MODES:  # Defensive invariant for future policy edits.
        raise WorkflowValidationError("difficulty policy selected an unsupported control mode")

    return validate_difficulty_profile(
        {
            "schema": DIFFICULTY_PROFILE_SCHEMA,
            "components": components,
            "control_mode": control_mode,
            "override_reason": override_reason,
            "aggregate_score": round(aggregate, 3),
            "policy_reasons": policy_reasons,
        }
    )
