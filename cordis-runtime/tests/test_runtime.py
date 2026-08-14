from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cordis_core import CordisRuntime
from cordis_memory import CognitiveStore
from cordis_runtime import CordisHostRuntime, CordisManagedSession, ManagedSessionError, RuntimeValidationError


class CordisHostRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.core = CordisRuntime(Path(self.tempdir.name) / "state.json")
        self.memory = CognitiveStore(Path(self.tempdir.name) / "cognition.db")
        self.runtime = CordisHostRuntime(self.core, self.memory)

    def tearDown(self) -> None:
        self.memory.close()
        self.core.close()
        self.tempdir.cleanup()

    @staticmethod
    def task(stakes: str = "medium", complexity: float = 0.4) -> dict:
        return {
            "task": {
                "goal": "Fix the login integration test",
                "domain": "software",
                "project_id": "app",
                "strategy_id": "inspect_logs",
                "stakes": stakes,
            },
            "complexity": complexity,
            "current_step": "Inspect the login test logs",
            "constraints": ["Do not change the database schema"],
            "acceptance_evidence": ["login integration test passes"],
        }

    def test_begin_returns_compact_context_without_a_model(self) -> None:
        result = self.runtime.begin(self.task())
        self.assertEqual(result["control"]["mode"], "advisory")
        self.assertIn("[CORDIS CONTEXT]", result["model_context"])
        self.assertIn("Do not change the database schema", result["model_context"])
        self.assertEqual(result["focus"]["current_step"], "Inspect the login test logs")

    def test_low_complexity_low_stakes_task_uses_fast_mode(self) -> None:
        result = self.runtime.begin(self.task(stakes="low", complexity=0.1))
        self.assertEqual(result["control"]["mode"], "fast")
        self.assertTrue(result["control"]["execution_allowed"])
        self.assertEqual(result["exploration"]["mode"], "explore")

    def test_critical_task_signals_takeover_without_executing_it(self) -> None:
        result = self.runtime.begin(self.task(stakes="critical"))
        self.assertEqual(result["control"]["mode"], "takeover")
        self.assertFalse(result["control"]["execution_allowed"])

    def test_high_stakes_without_authorization_escalates(self) -> None:
        result = self.runtime.begin(self.task(stakes="high"))
        self.assertEqual(result["control"]["mode"], "high_intervention")
        self.assertIn("[CORDIS AUTHORIZATION]", result["model_context"])

    def test_action_check_detects_possible_drift(self) -> None:
        result = self.runtime.begin(self.task())
        aligned = self.runtime.check_action(
            result["task_id"],
            {"description": "Inspect login logs", "purpose": "Find the login test failure"},
        )
        drift = self.runtime.check_action(
            result["task_id"],
            {"description": "Change page colors", "purpose": "Improve visual styling"},
        )
        self.assertTrue(aligned["aligned"])
        self.assertFalse(drift["aligned"])
        self.assertTrue(aligned["heuristic"])
        self.assertIn("shared lexical terms", aligned["reason"])

    def test_destructive_action_requires_review_even_when_lexically_aligned(self) -> None:
        result = self.runtime.begin(self.task())
        review = self.runtime.check_action(
            result["task_id"],
            {"description": "Delete login database records", "purpose": "clean up database"},
        )
        self.assertTrue(review["aligned"])
        self.assertTrue(review["requires_review"])
        self.assertEqual(review["signal"], "destructive_action_review")

    def test_finish_closes_focus_and_changes_next_context(self) -> None:
        first = self.runtime.begin(self.task())
        self.runtime.finish(
            {
                "task_id": first["task_id"],
                "outcome": "failure",
                "attribution": "strategy",
                "lesson": "Inspect runtime configuration before changing application code.",
                "evidence": [
                    {"kind": "strategy", "passed": False, "summary": "log-only approach failed"}
                ],
            }
        )
        with self.assertRaises(RuntimeValidationError):
            self.runtime.check_action(
                first["task_id"], {"description": "Inspect logs", "purpose": "Find failure"}
            )
        second = self.runtime.begin(self.task())
        self.assertIn("repeat_failed_strategy:inspect_logs", second["model_context"])
        self.assertIn(second["control"]["mode"], {"high_intervention", "takeover"})
        self.assertEqual(second["exploration"]["mode"], "revalidate")

    def test_begin_injects_project_and_global_cognition_without_leaking_other_projects(self) -> None:
        self.memory.remember(
            kind="knowledge",
            subject="login architecture",
            content="This project uses a pooled PostgreSQL connection.",
            scope="project",
            project_id="app",
            source_id="app-readme",
        )
        self.memory.remember(
            kind="knowledge",
            subject="Windows paths",
            content="Quote shell paths containing spaces on Windows.",
            scope="global",
            source_id="platform-doc",
        )
        self.memory.remember(
            kind="knowledge",
            subject="other project secret",
            content="Do not leak this to app.",
            scope="project",
            project_id="other-project",
            source_id="other-readme",
        )
        result = self.runtime.begin(self.task())
        context = result["model_context"]
        self.assertIn("pooled PostgreSQL", context)
        self.assertNotIn("other project secret", context)

    def test_query_returns_only_novel_memory(self) -> None:
        self.memory.remember(
            kind="knowledge",
            subject="login pool",
            content="The login service uses a connection pool.",
            scope="project",
            project_id="app",
            source_id="doc-1",
        )
        result = self.runtime.begin(self.task())
        query = self.runtime.query(result["task_id"], intent="login connection pool")
        self.assertEqual(query["status"], "no_novel_cognition")

    def test_observe_records_arbitrary_tool_and_test_events(self) -> None:
        result = self.runtime.begin(self.task())
        event = self.runtime.observe(
            result["task_id"],
            {
                "event_type": "tool_failed",
                "tool": "shell",
                "subject": "pytest",
                "actual": "exit code 1",
                "expected": "tests pass",
                "error_class": "test_failure",
            },
        )
        self.assertEqual(event["event_type"], "tool_failed")
        self.assertGreaterEqual(self.memory.status()["edge_count"], 2)

    def test_focus_snapshot_can_be_restored_by_another_host(self) -> None:
        first = self.runtime.begin(self.task())
        snapshot = self.runtime.export_focus()
        restored = CordisHostRuntime(self.runtime.core, self.memory)
        restored.restore_focus(snapshot)
        action = restored.check_action(
            first["task_id"], {"description": "Inspect login logs", "purpose": "Find the login test failure"}
        )
        self.assertTrue(action["aligned"])

    def test_world_lessons_become_project_patterns_only_after_two_tasks(self) -> None:
        for source in ("first", "second"):
            current = self.runtime.begin(self.task())
            self.runtime.finish(
                {
                    "task_id": current["task_id"],
                    "outcome": "failure",
                    "attribution": "world",
                    "lesson": "The local provider is unavailable during maintenance.",
                    "evidence": [{"kind": "provider", "passed": False, "summary": source, "source_id": source}],
                }
            )
        patterns = self.memory.query(
            intent="provider unavailable maintenance", project_id="app", kinds=("pattern",)
        )
        self.assertEqual(patterns["items"][0]["status"], "active")
        self.assertEqual(patterns["items"][0]["scope"], "project")

    def test_managed_session_owns_start_evidence_and_successful_closure(self) -> None:
        session = CordisManagedSession(self.runtime)
        started = session.start(self.task())
        self.assertEqual(session.status, "active")
        self.assertEqual(started["managed_session"]["required_acceptance_ids"], ["criterion-1"])

        recorded = session.record(
            {
                "type": "test_passed",
                "subject": "login integration test",
                "summary": "pytest tests/test_login.py passed",
                "acceptance_id": "criterion-1",
                "tool": "pytest",
            }
        )
        self.assertEqual(recorded["evidence"]["kind"], "test")
        self.assertTrue(recorded["evidence"]["passed"])
        self.assertEqual(recorded["observation"]["event_type"], "test_passed")

        completed = session.complete(lesson="The login integration test now passes.")
        self.assertEqual(completed["learning"]["event"]["outcome"], "success")
        self.assertEqual(completed["managed_session"]["status"], "closed")
        self.assertEqual(session.status, "closed")

    def test_managed_session_rejects_malformed_and_out_of_order_host_events(self) -> None:
        session = CordisManagedSession(self.runtime)
        with self.assertRaises(ManagedSessionError):
            session.record({"type": "test_passed", "summary": "not started"})
        with self.assertRaises(ManagedSessionError):
            session.complete()

        session.start(self.task())
        with self.assertRaises(ManagedSessionError):
            session.start(self.task())
        with self.assertRaises(ManagedSessionError):
            session.record({"type": "test_passed"})
        with self.assertRaises(ManagedSessionError):
            session.record(
                {"type": "test_passed", "summary": "passed", "acceptance_id": "unknown-criterion"}
            )
        with self.assertRaises(ManagedSessionError):
            session.record({"type": "note", "summary": "context", "acceptance_id": "criterion-1"})

    def test_managed_session_derives_partial_when_required_evidence_is_incomplete(self) -> None:
        task = self.task()
        task["acceptance_evidence"] = [
            {"id": "tests", "description": "login integration test passes"},
            {"id": "artifact", "description": "release artifact exists"},
        ]
        session = CordisManagedSession(self.runtime)
        session.start(task)
        session.record(
            {
                "type": "test_passed",
                "summary": "login test passed",
                "acceptance_id": "tests",
            }
        )
        with self.assertRaises(ManagedSessionError):
            session.complete(outcome="success")
        completed = session.complete(lesson="The release artifact has not been created yet.")
        self.assertEqual(completed["learning"]["event"]["outcome"], "partial")


if __name__ == "__main__":
    unittest.main()
