from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cordis_core import CordisRuntime
from cordis_memory import CognitiveStore
from cordis_runtime import CordisHostRuntime, CordisWorkflowRuntime, WorkflowRuntimeError


class CordisWorkflowRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        self.memory = CognitiveStore(root / "cognition.db")
        self.core = CordisRuntime(root / "state.json")
        self.host = CordisHostRuntime(self.core, self.memory)
        self.state_path = root / "workflow.json"
        self.workflow = CordisWorkflowRuntime(self.host, self.state_path)

    def tearDown(self) -> None:
        self.workflow.close()
        self.core.close()
        self.memory.close()
        self.tempdir.cleanup()

    @staticmethod
    def start_payload(*, task_id: str = "workflow-test", stakes: str = "medium") -> dict:
        return {
            "task_id": task_id,
            "task": {
                "goal": "Validate the CORDIS workflow controller",
                "project_id": "cordis",
                "domain": "software",
                "stakes": stakes,
            },
            "scope": {"in": ["cordis-runtime"], "out": ["provider integrations"]},
            "constraints": ["Do not call a model."],
            "acceptance_evidence": [
                {"id": "verified", "description": "Workflow controller test passes", "required": True}
            ],
            "known_facts": [
                {"claim": "the runtime is pure Python", "evidence_ids": ["source-inspection"]}
            ],
            "unknowns": [],
            "complexity": 0.2,
            "irreversibility": 0.0,
            "novelty": 0.1,
        }

    @staticmethod
    def step(
        step_id: str,
        *,
        depends_on: list[str] | None = None,
        on_success: str = "finish",
        action_class: str = "verify",
        approval_required: bool = False,
        allowed_scope: list[str] | None = None,
        on_failure: str = "block",
    ) -> dict:
        return {
            "id": step_id,
            "objective": f"Produce evidence for {step_id}",
            "depends_on": depends_on or [],
            "allowed_scope": allowed_scope or ["cordis-runtime"],
            "action_class": action_class,
            "method": {"recommended": "deterministic_validation", "alternatives": []},
            "tool_policy": {"recommended": ["local_validation"], "allowed": ["local_validation"], "forbidden": []},
            "model_requirements": {"reasoning": 0.0, "coding": 0.0, "tool_use": 0.0, "context_capacity": 0.0, "review": 0.0},
            "required_evidence": [f"{step_id} passes"],
            "approval_required": approval_required,
            "retry_limit": 0,
            "stop_when": [f"{step_id} fails"],
            "on_success": on_success,
            "on_failure": on_failure,
        }

    @classmethod
    def plan(cls, started: dict, *, version: int = 1, steps: list[dict] | None = None) -> dict:
        return {
            "schema": "cordis.plan.v1",
            "plan_id": f"plan-{version}",
            "version": version,
            "task_id": started["task_id"],
            "workflow_id": started["workflow_id"],
            "goal": started["task"]["goal"],
            "assumptions": [],
            "alternatives_considered": [],
            "steps": steps or [cls.step("S1")],
            "completion_gate": ["workflow test passes"],
        }

    @staticmethod
    def result(started: dict, plan: dict, step_id: str, *, status: str = "success") -> dict:
        passed = status == "success"
        return {
            "schema": "cordis.step-result.v1",
            "task_id": started["task_id"],
            "plan_id": plan["plan_id"],
            "plan_version": plan["version"],
            "step_id": step_id,
            "status": status,
            "actions": [f"Ran {step_id}"],
            "observations": [],
            "artifacts": ["tests/test_workflow.py"],
            "evidence": [
                {
                    **{
                        "kind": "test",
                        "summary": f"{step_id} passes",
                        "passed": passed,
                    },
                    **({"acceptance_id": "verified"} if passed else {}),
                }
            ],
            "errors": [] if passed else [{"kind": "validation", "summary": f"{step_id} failed"}],
            "proposed_next": None,
        }

    def test_persists_plan_and_closes_the_learning_loop(self) -> None:
        started = self.workflow.begin(self.start_payload())
        plan = self.plan(started)
        active = self.workflow.submit_plan(started["workflow_id"], plan)
        self.assertEqual(active["current_step"]["id"], "S1")

        restored = CordisWorkflowRuntime(self.host, self.state_path)
        try:
            self.assertEqual(restored.get(started["workflow_id"])["current_step"]["id"], "S1")
            finished = restored.submit_step_result(
                started["workflow_id"], self.result(started, plan, "S1")
            )
            self.assertEqual(finished["status"], "finished")
            closed = restored.finish(started["workflow_id"])
            self.assertEqual(closed["status"], "closed")
            self.assertEqual(closed["terminal_feedback"]["learning"]["event"]["outcome"], "success")
        finally:
            restored.close()

        next_ir = self.host.core.preflight(
            {
                "task": {
                    "goal": started["task"]["goal"],
                    "project_id": "cordis",
                    "domain": "software",
                    "strategy_id": "workflow_default",
                    "stakes": "medium",
                }
            }
        )
        self.assertEqual(next_ir["prediction"]["strategy_evidence"]["successes"], 1)

    def test_rejects_plan_that_escapes_scope(self) -> None:
        started = self.workflow.begin(self.start_payload())
        plan = self.plan(started, steps=[self.step("S1", allowed_scope=["provider integrations"])])
        with self.assertRaisesRegex(WorkflowRuntimeError, "exceeds task scope"):
            self.workflow.submit_plan(started["workflow_id"], plan)

    def test_critical_change_requires_approval(self) -> None:
        started = self.workflow.begin(self.start_payload(stakes="critical"))
        plan = self.plan(started, steps=[self.step("S1", action_class="change", approval_required=False)])
        with self.assertRaisesRegex(WorkflowRuntimeError, "require approval|may not include change"):
            self.workflow.submit_plan(started["workflow_id"], plan)

    def test_approval_gate_prevents_and_then_allows_a_change_step(self) -> None:
        started = self.workflow.begin(self.start_payload(stakes="high"))
        plan = self.plan(
            started,
            steps=[self.step("S1", action_class="change", approval_required=True)],
        )
        waiting = self.workflow.submit_plan(started["workflow_id"], plan)
        self.assertEqual(waiting["status"], "awaiting_approval")
        with self.assertRaisesRegex(WorkflowRuntimeError, "not accepting step results"):
            self.workflow.submit_step_result(started["workflow_id"], self.result(started, plan, "S1"))
        approved = self.workflow.approve_step(
            started["workflow_id"], "S1", approved_by="maintainer", reason="scope reviewed"
        )
        self.assertEqual(approved["status"], "active")
        self.assertEqual(
            self.workflow.submit_step_result(started["workflow_id"], self.result(started, plan, "S1"))["status"],
            "finished",
        )

    def test_rejects_out_of_order_step_result(self) -> None:
        started = self.workflow.begin(self.start_payload())
        plan = self.plan(
            started,
            steps=[self.step("S1", on_success="S2"), self.step("S2", depends_on=["S1"])],
        )
        self.workflow.submit_plan(started["workflow_id"], plan)
        with self.assertRaisesRegex(WorkflowRuntimeError, "current active step"):
            self.workflow.submit_step_result(started["workflow_id"], self.result(started, plan, "S2"))

    def test_requires_replan_before_replacement_plan(self) -> None:
        started = self.workflow.begin(self.start_payload())
        plan = self.plan(started, steps=[self.step("S1", on_failure="replan")])
        self.workflow.submit_plan(started["workflow_id"], plan)
        replan = self.plan(started, version=2)
        with self.assertRaisesRegex(WorkflowRuntimeError, "only allowed after replan"):
            self.workflow.replan(started["workflow_id"], replan)

        failed = self.result(started, plan, "S1", status="failure")
        self.workflow.submit_step_result(started["workflow_id"], failed)
        replacement = self.workflow.replan(started["workflow_id"], replan)
        self.assertEqual(replacement["plan"]["version"], 2)

    def test_failure_retry_limit_keeps_the_same_step_active_once(self) -> None:
        started = self.workflow.begin(self.start_payload())
        step = self.step("S1", on_failure="block")
        step["retry_limit"] = 1
        plan = self.plan(started, steps=[step])
        self.workflow.submit_plan(started["workflow_id"], plan)
        first_failure = self.workflow.submit_step_result(
            started["workflow_id"], self.result(started, plan, "S1", status="failure")
        )
        self.assertEqual(first_failure["status"], "active")
        second_failure = self.workflow.submit_step_result(
            started["workflow_id"], self.result(started, plan, "S1", status="failure")
        )
        self.assertEqual(second_failure["status"], "blocked")

    def test_rejects_parallel_dag_until_a_scheduler_exists(self) -> None:
        started = self.workflow.begin(self.start_payload())
        plan = self.plan(
            started,
            steps=[self.step("S1", on_success="S2"), self.step("S2", depends_on=["S1"]), self.step("S3", depends_on=["S1"])],
        )
        with self.assertRaisesRegex(WorkflowRuntimeError, "single sequential success path"):
            self.workflow.submit_plan(started["workflow_id"], plan)


if __name__ == "__main__":
    unittest.main()
