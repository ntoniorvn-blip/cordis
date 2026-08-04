from __future__ import annotations

import json
import unittest
from pathlib import Path

from cordis_core import (
    DIFFICULTY_PROFILE_SCHEMA,
    PLAN_SCHEMA,
    STEP_RESULT_SCHEMA,
    TASK_CONTRACT_SCHEMA,
    WorkflowValidationError,
    assess_difficulty,
    build_task_contract,
    validate_difficulty_profile,
    validate_plan,
    validate_step_result,
    validate_task_contract,
)


class WorkflowContractTests(unittest.TestCase):
    @staticmethod
    def task() -> dict:
        return {
            "schema": TASK_CONTRACT_SCHEMA,
            "task_id": "task-contract-test",
            "goal": "Add a validated workflow contract",
            "project_id": "cordis",
            "domain": "software",
            "stakes": "medium",
            "stakeholders": ["maintainer"],
            "motivation": "Make later planning machine-checkable.",
            "scope": {"in": ["cordis-core"], "out": ["provider integrations"]},
            "constraints": ["Do not modify public runtime behavior."],
            "acceptance_evidence": [
                {"id": "tests", "description": "Contract tests pass", "required": True}
            ],
            "known_facts": [
                {"claim": "Core has no provider dependency", "evidence_ids": ["source-inspection"]}
            ],
            "unknowns": [{"question": "Which provider will plan later?", "material": False}],
            "completeness": {"score": 0.9, "blocking_gaps": []},
        }

    @staticmethod
    def difficulty() -> dict:
        return {
            "schema": DIFFICULTY_PROFILE_SCHEMA,
            "components": {
                "complexity": {"score": 0.5, "reasons": ["four related contracts"]},
                "uncertainty": {"score": 0.2, "reasons": ["existing design is documented"]},
                "impact": {"score": 0.4, "reasons": ["new additive API"]},
                "irreversibility": {"score": 0.1, "reasons": ["change is reversible"]},
                "novelty": {"score": 0.6, "reasons": ["new workflow layer"]},
                "evidence_deficit": {"score": 0.3, "reasons": ["fixtures cover the contract"]},
            },
            "control_mode": "high_intervention",
            "override_reason": None,
        }

    @staticmethod
    def step(step_id: str, dependencies: list[str], on_success: str) -> dict:
        return {
            "id": step_id,
            "objective": f"Produce evidence for {step_id}",
            "depends_on": dependencies,
            "allowed_scope": ["cordis-core"],
            "action_class": "verify",
            "method": {"recommended": "deterministic_validation", "alternatives": []},
            "tool_policy": {
                "recommended": ["local_validation"],
                "allowed": ["local_validation"],
                "forbidden": ["external_write"],
            },
            "model_requirements": {
                "reasoning": 0.2,
                "coding": 0.0,
                "tool_use": 0.1,
                "context_capacity": 0.1,
                "review": 0.2,
            },
            "required_evidence": [f"{step_id} test passes"],
            "approval_required": False,
            "retry_limit": 1,
            "stop_when": ["contract validation fails twice"],
            "on_success": on_success,
            "on_failure": "replan",
        }

    @classmethod
    def plan(cls) -> dict:
        return {
            "schema": PLAN_SCHEMA,
            "plan_id": "plan-contract-test",
            "version": 1,
            "task_id": "task-contract-test",
            "workflow_id": "feature.v1",
            "goal": "Add validated contracts",
            "assumptions": [{"claim": "source tree is writable", "confidence_id": "cf-source"}],
            "alternatives_considered": ["keep untyped payloads"],
            "steps": [
                cls.step("S1", [], "S2"),
                cls.step("S2", ["S1"], "finish"),
            ],
            "completion_gate": ["all contract tests pass"],
        }

    @staticmethod
    def result() -> dict:
        return {
            "schema": STEP_RESULT_SCHEMA,
            "task_id": "task-contract-test",
            "plan_id": "plan-contract-test",
            "plan_version": 1,
            "step_id": "S1",
            "status": "success",
            "actions": ["Ran unit tests"],
            "observations": ["Validation accepted the fixture"],
            "artifacts": ["tests/test_contracts.py"],
            "evidence": [{"kind": "test", "summary": "contract fixture passed", "passed": True}],
            "errors": [],
            "proposed_next": "S2",
        }

    def test_contracts_normalize_valid_values(self) -> None:
        task = validate_task_contract(self.task())
        difficulty = validate_difficulty_profile(self.difficulty())
        plan = validate_plan(self.plan())
        result = validate_step_result(self.result())

        self.assertEqual(task["acceptance_evidence"][0]["id"], "tests")
        self.assertEqual(difficulty["components"]["novelty"]["score"], 0.6)
        self.assertEqual([step["id"] for step in plan["steps"]], ["S1", "S2"])
        self.assertEqual(result["status"], "success")

    def test_json_fixture_round_trips_through_all_contracts(self) -> None:
        fixture_path = Path(__file__).parent / "fixtures" / "workflow_contracts.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        self.assertEqual(validate_task_contract(fixture["task"])["task_id"], "task-fixture")
        self.assertEqual(
            validate_difficulty_profile(fixture["difficulty"])["control_mode"], "advisory"
        )
        self.assertEqual(validate_plan(fixture["plan"])["plan_id"], "plan-fixture")
        self.assertEqual(validate_step_result(fixture["step_result"])["step_id"], "S1")

    def test_task_rejects_missing_material_acceptance_evidence(self) -> None:
        task = self.task()
        task.pop("acceptance_evidence")
        with self.assertRaises(WorkflowValidationError):
            validate_task_contract(task)

    def test_difficulty_requires_all_six_reasoned_axes(self) -> None:
        difficulty = self.difficulty()
        difficulty["components"].pop("novelty")
        with self.assertRaises(WorkflowValidationError):
            validate_difficulty_profile(difficulty)

    def test_plan_rejects_missing_dependency(self) -> None:
        plan = self.plan()
        plan["steps"][1]["depends_on"] = ["missing"]
        with self.assertRaises(WorkflowValidationError):
            validate_plan(plan)

    def test_plan_rejects_dependency_cycle(self) -> None:
        plan = self.plan()
        plan["steps"][0]["depends_on"] = ["S2"]
        with self.assertRaises(WorkflowValidationError):
            validate_plan(plan)

    def test_plan_rejects_recommended_tool_outside_allowed_policy(self) -> None:
        plan = self.plan()
        plan["steps"][0]["tool_policy"]["recommended"] = ["not-allowed"]
        with self.assertRaises(WorkflowValidationError):
            validate_plan(plan)

    def test_step_result_rejects_unknown_status(self) -> None:
        result = self.result()
        result["status"] = "invented"
        with self.assertRaises(WorkflowValidationError):
            validate_step_result(result)

    def test_existing_preflight_input_builds_a_complete_task_contract(self) -> None:
        task = build_task_contract(
            {
                "task": {
                    "goal": "Inspect a repository",
                    "project_id": "cordis",
                    "domain": "software",
                    "stakes": "low",
                },
                "constraints": ["Read only"],
            },
            task_id="task-from-preflight",
        )
        self.assertEqual(task["task_id"], "task-from-preflight")
        self.assertEqual(task["acceptance_evidence"][0]["id"], "criterion-1")
        self.assertEqual(task["constraints"], ["Read only"])

    def test_difficulty_assessment_records_all_six_axes_and_policy_reasons(self) -> None:
        profile = assess_difficulty(
            self.task(),
            declared_complexity=0.6,
            novelty=0.7,
            novelty_reason="No matching workflow exists yet.",
        )
        self.assertEqual(set(profile["components"]), {
            "complexity",
            "uncertainty",
            "impact",
            "irreversibility",
            "novelty",
            "evidence_deficit",
        })
        self.assertEqual(profile["control_mode"], "advisory")
        self.assertTrue(profile["policy_reasons"])

    def test_irreversibility_overrides_low_aggregate_difficulty(self) -> None:
        task = self.task()
        task["stakes"] = "low"
        task["known_facts"] = [{"claim": "target is reversible", "evidence_ids": ["ev-1"]}]
        profile = assess_difficulty(
            task,
            declared_complexity=0.05,
            novelty=0.05,
            irreversibility=0.95,
        )
        self.assertLess(profile["aggregate_score"], 0.35)
        self.assertEqual(profile["control_mode"], "takeover")
        self.assertIn("overrides aggregate", profile["override_reason"])

    def test_impact_overrides_low_aggregate_difficulty(self) -> None:
        task = self.task()
        task["stakes"] = "critical"
        task["known_facts"] = [{"claim": "target is well understood", "evidence_ids": ["ev-1"]}]
        task["unknowns"] = []
        profile = assess_difficulty(
            task,
            declared_complexity=0.0,
            novelty=0.0,
            irreversibility=0.0,
        )

        self.assertLess(profile["aggregate_score"], 0.5)
        self.assertEqual(profile["control_mode"], "takeover")
        self.assertIn("critical impact", profile["override_reason"])


if __name__ == "__main__":
    unittest.main()
