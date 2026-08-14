from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cordis_bridge import CordisService


class CordisServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tempdir.name) / ".cordis"

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    @staticmethod
    def task() -> dict:
        return {
            "task": {
                "goal": "Inspect the login integration test logs",
                "domain": "software",
                "project_id": "bridge-test",
                "strategy_id": "inspect_logs",
                "stakes": "medium",
            },
            "complexity": 0.4,
            "current_step": "Inspect the failing integration test",
            "constraints": ["Do not change the database schema"],
            "acceptance_evidence": ["login integration test passes"],
        }

    def test_service_persists_active_focus_for_a_new_process(self) -> None:
        with CordisService(self.data_dir) as first:
            begin = first.begin(self.task())
        task_id = begin["result"]["task_id"]

        with CordisService(self.data_dir) as second:
            action = second.check_action(
                {
                    "task_id": task_id,
                    "action": {"description": "Inspect login logs", "purpose": "Find test failure"},
                }
            )
            self.assertTrue(action["result"]["aligned"])
            second.observe(
                {
                    "task_id": task_id,
                    "event": {
                        "event_type": "tool_failed",
                        "tool": "shell",
                        "subject": "integration test",
                        "expected": "tests pass",
                        "actual": "exit code 1",
                        "error_class": "test_failure",
                    },
                }
            )
            second.finish(
                {
                    "task_id": task_id,
                    "outcome": "failure",
                    "attribution": "strategy",
                    "lesson": "Inspect configuration before relying only on logs.",
                    "evidence": [{"kind": "strategy", "passed": False, "summary": "log-only approach failed"}],
                }
            )

        with CordisService(self.data_dir) as third:
            changed = third.begin(self.task())
            context = changed["result"]
            self.assertEqual(context["cognitive_ir"]["strategy"]["status"], "avoid_until_revalidated")
            self.assertEqual(context["control"]["mode"], "high_intervention")
            self.assertIn("repeat_failed_strategy:inspect_logs", context["model_context"])
            self.assertEqual(third.status()["active_task_count"], 1)

    def test_status_combines_core_memory_and_active_tasks(self) -> None:
        with CordisService(self.data_dir) as service:
            service.begin(self.task())
            status = service.status()
            self.assertEqual(status["active_task_count"], 1)
            self.assertIn("core", status)
            self.assertIn("memory", status)

    def test_begin_injects_host_context_and_model_context_line(self) -> None:
        fake_context = {
            "schema": "cordis.host-context.v1",
            "at": "2026-08-08T00:00:00Z",
            "codex": {
                "present": True,
                "config_path": "C:\\Users\\pc\\.codex\\config.toml",
                "sessions_dir": "C:\\Users\\pc\\.codex\\sessions",
                "memories_dir": "C:\\Users\\pc\\.codex\\memories",
                "sessions_present": True,
                "memories_present": True,
                "model": "deepseek-v4-flash",
                "provider": "deepseek",
                "model_catalog": "~/.codex/models.json",
                "cordis_mcp_configured": True,
            },
            "hermes": {"present": False},
        }
        with mock.patch("cordis_bridge.service.discover", return_value=fake_context):
            with CordisService(self.data_dir) as service:
                begin = service.begin(self.task())
        result = begin["result"]
        self.assertEqual(result["host_context"], fake_context)
        self.assertIn("[CORDIS HOST]", result["model_context"])
        self.assertIn("provider=deepseek", result["model_context"])
        self.assertIn("cordis_mcp_configured=True", result["model_context"])

    def test_finish_appends_memory_summary_increment(self) -> None:
        with CordisService(self.data_dir) as service:
            begin = service.begin(self.task())
            task_id = begin["result"]["task_id"]
            service.observe(
                {
                    "task_id": task_id,
                    "event": {"event_type": "tool_ok", "tool": "shell", "subject": "test run", "actual": "passed"},
                }
            )
            finished = service.finish(
                {
                    "task_id": task_id,
                    "outcome": "success",
                    "lesson": "Inspect logs with a bounded read.",
                    "evidence": [
                        {
                            "kind": "validation",
                            "passed": True,
                            "summary": "test passed",
                            "acceptance_id": "criterion-1",
                        }
                    ],
                }
            )
        summary_path = Path(finished["result"]["memory_summary_path"])
        self.assertTrue(summary_path.exists())
        text = summary_path.read_text(encoding="utf-8")
        self.assertIn("| success |", text)
        self.assertIn("Inspect the login integration test logs", text)
        self.assertIn("Inspect logs with a bounded read.", text)

    def test_two_concurrent_services_do_not_lose_each_others_state(self) -> None:
        task_a = self.task()
        task_b = self.task()
        task_b["task"]["goal"] = "Verify a second concurrent CORDIS task"
        task_b["task"]["strategy_id"] = "concurrent_task_b"
        task_b["acceptance_evidence"] = ["second task completes"]
        with CordisService(self.data_dir) as first, CordisService(self.data_dir) as second:
            first_id = first.begin(task_a)["result"]["task_id"]
            second_id = second.begin(task_b)["result"]["task_id"]
            self.assertNotEqual(first_id, second_id)
            first.finish(
                {
                    "task_id": first_id,
                    "outcome": "success",
                    "lesson": "First concurrent task finished.",
                    "evidence": [
                        {"kind": "validation", "passed": True, "summary": "first passed", "acceptance_id": "criterion-1"}
                    ],
                }
            )
            second.finish(
                {
                    "task_id": second_id,
                    "outcome": "success",
                    "lesson": "Second concurrent task finished.",
                    "evidence": [
                        {"kind": "validation", "passed": True, "summary": "second passed", "acceptance_id": "criterion-1"}
                    ],
                }
            )
        with CordisService(self.data_dir) as third:
            status = third.status()
            self.assertGreaterEqual(status["core"]["task_count"], 2)
            self.assertGreaterEqual(status["core"]["episode_count"], 2)
            self.assertEqual(status["active_task_count"], 0)

    def test_workflow_lifecycle_survives_separate_service_processes(self) -> None:
        payload = {
            "task_id": "workflow-bridge-test",
            "task": {
                "goal": "Verify workflow service persistence",
                "project_id": "bridge-test",
                "domain": "software",
                "stakes": "low",
            },
            "scope": {"in": ["cordis-bridge"], "out": []},
            "constraints": ["No network"],
            "acceptance_evidence": [
                {"id": "verified", "description": "workflow service test passes", "required": True}
            ],
            "known_facts": [{"claim": "service persists local state", "evidence_ids": ["test"]}],
            "unknowns": [],
            "complexity": 0.1,
            "novelty": 0.0,
        }
        with CordisService(self.data_dir) as first:
            started = first.workflow_begin(payload)["result"]

        plan = {
            "schema": "cordis.plan.v1",
            "plan_id": "workflow-bridge-plan",
            "version": 1,
            "task_id": started["task_id"],
            "workflow_id": started["workflow_id"],
            "goal": started["task"]["goal"],
            "assumptions": [],
            "alternatives_considered": [],
            "completion_gate": ["workflow service test passes"],
            "steps": [
                {
                    "id": "S1",
                    "objective": "Run workflow service test",
                    "depends_on": [],
                    "allowed_scope": ["cordis-bridge"],
                    "action_class": "verify",
                    "method": {"recommended": "unittest", "alternatives": []},
                    "tool_policy": {"recommended": ["shell"], "allowed": ["shell"], "forbidden": []},
                    "model_requirements": {"reasoning": 0, "coding": 0, "tool_use": 0, "context_capacity": 0, "review": 0},
                    "required_evidence": ["S1 passes"],
                    "approval_required": False,
                    "retry_limit": 0,
                    "stop_when": ["test fails"],
                    "on_success": "finish",
                    "on_failure": "block",
                }
            ],
        }
        with CordisService(self.data_dir) as second:
            active = second.workflow_submit_plan(
                {"workflow_id": started["workflow_id"], "plan": plan}
            )["result"]
            self.assertEqual(active["current_step"]["id"], "S1")

        result = {
            "schema": "cordis.step-result.v1",
            "task_id": started["task_id"],
            "plan_id": plan["plan_id"],
            "plan_version": 1,
            "step_id": "S1",
            "status": "success",
            "actions": ["Ran service test"],
            "observations": [],
            "artifacts": [],
            "evidence": [
                {"kind": "test", "summary": "S1 passes", "passed": True, "acceptance_id": "verified"}
            ],
            "errors": [],
            "proposed_next": None,
        }
        with CordisService(self.data_dir) as third:
            third.workflow_submit_step_result(
                {"workflow_id": started["workflow_id"], "step_result": result}
            )
            closed = third.workflow_finish({"workflow_id": started["workflow_id"]})["result"]
            self.assertEqual(closed["status"], "closed")
            self.assertEqual(third.status()["workflow"]["status_counts"], {"closed": 1})
