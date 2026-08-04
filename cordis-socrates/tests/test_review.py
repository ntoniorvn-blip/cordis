from __future__ import annotations

import unittest

from cordis_core import assess_difficulty, build_task_contract
from cordis_socrates import BOUNDARY_REVIEW_SCHEMA, CordisGoalMode, CordisSocrates, SocratesError


def task(*, stakes: str = "medium", unknowns: list[dict] | None = None) -> dict:
    return build_task_contract(
        {
            "goal": "Implement a bounded change",
            "project_id": "cordis",
            "domain": "software",
            "stakes": stakes,
            "scope": {"in": ["cordis-socrates"], "out": ["credentials"]},
            "constraints": ["Do not execute tools during review."],
            "acceptance_evidence": ["review result is valid"],
        },
        task_id="socrates-test",
        scope={"in": ["cordis-socrates"], "out": ["credentials"]},
        unknowns=unknowns or [],
    )


def difficulty(value: dict, *, complexity: float = 0.2, impact: float = 0.0) -> dict:
    return assess_difficulty(
        value,
        declared_complexity=complexity,
        irreversibility=impact,
        novelty=0.1,
        novelty_reason="test boundary",
    )


def response(value: dict, *, requirement: str = "not_required", route: str = "direct") -> dict:
    return {
        "schema": BOUNDARY_REVIEW_SCHEMA,
        "task_id": value["task_id"],
        "goal": value["goal"],
        "verdict": "allow",
        "planner": {"requirement": requirement, "route": route, "reason": "test"},
        "boundaries": {"capability": [], "permission": [], "scope_in": [], "scope_out": [], "evidence": []},
        "questions": [],
        "rationale": "test",
    }


class SocratesReviewTests(unittest.TestCase):
    def test_normal_goal_can_route_direct_when_planner_is_off(self) -> None:
        current = task()
        reviewer = CordisSocrates(lambda request: response(request["task"]))
        result = reviewer.review(
            task=current,
            difficulty=difficulty(current),
            cognitive_ir={},
            planner_enabled=False,
        )
        self.assertEqual(result["verdict"], "allow")
        self.assertEqual(result["planner"]["route"], "direct")
        self.assertIn("cordis-socrates", result["boundaries"]["scope_in"])

    def test_high_complexity_forces_planner_and_cannot_be_bypassed(self) -> None:
        current = task()
        reviewer = CordisSocrates(lambda request: response(request["task"], requirement="not_required"))
        result = reviewer.review(
            task=current,
            difficulty=difficulty(current, complexity=0.9),
            cognitive_ir={},
            planner_enabled=False,
        )
        self.assertEqual(result["verdict"], "needs_planner")
        self.assertEqual(result["planner"]["route"], "planner")
        self.assertEqual(result["planner"]["requirement"], "required")

    def test_goal_mode_routes_a_simple_goal_to_the_existing_main_model(self) -> None:
        current = task()
        mode = CordisGoalMode(CordisSocrates(lambda request: response(request["task"])))
        started = mode.begin(
            task=current,
            difficulty=difficulty(current),
            cognitive_ir={},
            planner_enabled=False,
        )
        self.assertEqual(started["next_route"], "direct")
        self.assertIn("[CORDIS GOAL CONTEXT]", started["model_context"])

    def test_material_unknown_forces_clarification(self) -> None:
        current = task(unknowns=[{"question": "Which deployment target is in scope?", "material": True}])
        reviewer = CordisSocrates(lambda request: response(request["task"]))
        result = reviewer.review(
            task=current,
            difficulty=difficulty(current),
            cognitive_ir={},
            planner_enabled=True,
        )
        self.assertEqual(result["verdict"], "needs_clarification")
        self.assertEqual(result["planner"]["route"], "clarify")

    def test_model_output_is_strictly_validated(self) -> None:
        current = task()
        reviewer = CordisSocrates(lambda _: {"verdict": "allow"})
        with self.assertRaisesRegex(SocratesError, "schema"):
            reviewer.review(task=current, difficulty=difficulty(current), cognitive_ir={}, planner_enabled=True)


if __name__ == "__main__":
    unittest.main()
