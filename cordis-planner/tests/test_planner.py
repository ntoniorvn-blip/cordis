from __future__ import annotations

import unittest

from cordis_core import assess_difficulty, build_task_contract
from cordis_planner import CordisPlanMode, CordisPlanner, PlannerError


class CordisPlannerTests(unittest.TestCase):
    @staticmethod
    def task() -> dict:
        return build_task_contract(
            {
                "task": {
                    "goal": "Validate a planner proposal",
                    "project_id": "cordis",
                    "domain": "software",
                    "stakes": "low",
                },
                "constraints": ["Do not call external services."],
                "acceptance_evidence": [{"id": "test", "description": "planner test passes", "required": True}],
            },
            task_id="planner-task",
            scope={"in": ["cordis-planner"], "out": ["provider integrations"]},
            known_facts=[{"claim": "a test double is available", "evidence_ids": ["test"]}],
            unknowns=[],
        )

    @classmethod
    def plan(cls) -> dict:
        return {
            "schema": "cordis.plan.v1",
            "plan_id": "planner-plan",
            "version": 1,
            "task_id": "planner-task",
            "workflow_id": "workflow:planner-task",
            "goal": "Validate a planner proposal",
            "assumptions": [],
            "alternatives_considered": [],
            "completion_gate": ["planner test passes"],
            "steps": [
                {
                    "id": "S1",
                    "objective": "Validate the plan contract",
                    "depends_on": [],
                    "allowed_scope": ["cordis-planner"],
                    "action_class": "verify",
                    "method": {"recommended": "deterministic_validation", "alternatives": []},
                    "tool_policy": {"recommended": ["local_test"], "allowed": ["local_test"], "forbidden": []},
                    "model_requirements": {"reasoning": 0.1, "coding": 0, "tool_use": 0, "context_capacity": 0, "review": 0.1},
                    "required_evidence": ["planner test passes"],
                    "approval_required": False,
                    "retry_limit": 0,
                    "stop_when": ["validation fails"],
                    "on_success": "finish",
                    "on_failure": "block",
                }
            ],
        }

    def test_builds_compact_provider_neutral_request(self) -> None:
        task = self.task()
        difficulty = assess_difficulty(task, declared_complexity=0.1, novelty=0.0)
        request = CordisPlanner.request(
            workflow_id="workflow:planner-task",
            task=task,
            difficulty=difficulty,
            cognitive_ir={"schema": "cordis.cognitive.v1", "strategy": {"prefer": ["verify"]}},
        )
        self.assertIn("Return one JSON object only", request["prompt"])
        self.assertEqual(request["plan_contract"]["schema"], "cordis.plan.v1")

    def test_fast_route_direct_for_simple_authorized_work(self) -> None:
        task = self.task()
        task["authorization"] = {
            "status": "granted",
            "basis": "owner approval",
            "network_profile": "offline",
        }
        difficulty = assess_difficulty(task, declared_complexity=0.1, novelty=0.0)
        route = CordisPlanner.fast_route(task=task, difficulty=difficulty)
        self.assertEqual(route["schema"], "cordis.fast-route.v1")
        self.assertEqual(route["route"], "direct")
        self.assertTrue(route["execution_allowed"])
        self.assertFalse(route["planner_required"])

    def test_fast_route_blocks_high_impact_work_without_authorization(self) -> None:
        task = self.task()
        task["stakes"] = "high"
        task["authorization"] = {"status": "pending", "network_profile": "offline"}
        difficulty = assess_difficulty(task, declared_complexity=0.5, irreversibility=0.9)
        route = CordisPlanner.fast_route(task=task, difficulty=difficulty)
        self.assertEqual(route["route"], "authorization_required")
        self.assertFalse(route["execution_allowed"])

    def test_fast_route_requires_plan_for_complex_work(self) -> None:
        task = self.task()
        task["authorization"] = {
            "status": "granted",
            "basis": "owner approval",
            "network_profile": "offline",
        }
        difficulty = assess_difficulty(task, declared_complexity=0.9, novelty=0.0)
        route = CordisPlanner.fast_route(task=task, difficulty=difficulty)
        self.assertEqual(route["route"], "plan")
        self.assertTrue(route["planner_required"])

    def test_plan_mode_fast_returns_direct_route_without_model(self) -> None:
        task = self.task()
        task["authorization"] = {
            "status": "granted",
            "basis": "owner approval",
            "network_profile": "offline",
        }
        difficulty = assess_difficulty(task, declared_complexity=0.1, novelty=0.0)
        mode = CordisPlanMode(CordisPlanner(lambda _: self.plan()))
        result = mode.fast(
            workflow_id="workflow:planner-task",
            task=task,
            difficulty=difficulty,
        )
        self.assertEqual(result["status"], "fast_route")
        self.assertEqual(result["next_route"], "direct")
        self.assertTrue(result["execution_allowed"])

    def test_carries_a_goal_mode_boundary_review_into_the_planner_request(self) -> None:
        task = self.task()
        difficulty = assess_difficulty(task, declared_complexity=0.1, novelty=0.0)
        review = {
            "schema": "cordis.boundary-review.v1",
            "task_id": task["task_id"],
            "goal": task["goal"],
            "verdict": "allow",
            "planner": {"requirement": "recommended", "route": "planner"},
        }
        request = CordisPlanner.request(
            workflow_id="workflow:planner-task",
            task=task,
            difficulty=difficulty,
            cognitive_ir={},
            boundary_review=review,
        )
        self.assertEqual(request["boundary_review"], review)
        self.assertIn("boundary_review", request["prompt"])

    def test_validates_model_output_without_granting_execution(self) -> None:
        task = self.task()
        difficulty = assess_difficulty(task, declared_complexity=0.1, novelty=0.0)
        planner = CordisPlanner(lambda _: self.plan())
        plan = planner.propose(
            workflow_id="workflow:planner-task",
            task=task,
            difficulty=difficulty,
            cognitive_ir={"schema": "cordis.cognitive.v1"},
        )
        self.assertEqual(plan["plan_id"], "planner-plan")

    def test_rejects_prose_or_wrong_task_from_model(self) -> None:
        task = self.task()
        difficulty = assess_difficulty(task, declared_complexity=0.1, novelty=0.0)
        with self.assertRaisesRegex(PlannerError, "JSON PlanIR"):
            CordisPlanner(lambda _: "I would inspect the code first.").propose(
                workflow_id="workflow:planner-task", task=task, difficulty=difficulty, cognitive_ir={}
            )
        wrong = self.plan()
        wrong["task_id"] = "other"
        with self.assertRaisesRegex(PlannerError, "another task"):
            CordisPlanner(lambda _: wrong).propose(
                workflow_id="workflow:planner-task", task=task, difficulty=difficulty, cognitive_ir={}
            )

    def test_plan_mode_blocks_fallback_when_socrates_requires_a_plan(self) -> None:
        task = self.task()
        difficulty = assess_difficulty(task, declared_complexity=0.1, novelty=0.0)
        review = {
            "schema": "cordis.boundary-review.v1",
            "task_id": task["task_id"],
            "goal": task["goal"],
            "verdict": "allow",
            "planner": {"requirement": "required", "route": "planner"},
        }
        mode = CordisPlanMode(CordisPlanner(lambda _: "not JSON"))
        result = mode.propose(
            workflow_id="workflow:planner-task",
            task=task,
            difficulty=difficulty,
            cognitive_ir={},
            boundary_review=review,
        )
        self.assertEqual(result["status"], "planner_failed")
        self.assertEqual(result["next_route"], "repair_planner")
        self.assertFalse(result["execution_allowed"])

    def test_plan_mode_allows_socrates_approved_direct_fallback(self) -> None:
        task = self.task()
        difficulty = assess_difficulty(task, declared_complexity=0.1, novelty=0.0)
        review = {
            "schema": "cordis.boundary-review.v1",
            "task_id": task["task_id"],
            "goal": task["goal"],
            "verdict": "allow",
            "planner": {"requirement": "recommended", "route": "planner"},
        }
        mode = CordisPlanMode(CordisPlanner(lambda _: "not JSON"))
        result = mode.propose(
            workflow_id="workflow:planner-task",
            task=task,
            difficulty=difficulty,
            cognitive_ir={},
            boundary_review=review,
        )
        self.assertEqual(result["next_route"], "direct")
        self.assertTrue(result["execution_allowed"])


if __name__ == "__main__":
    unittest.main()
