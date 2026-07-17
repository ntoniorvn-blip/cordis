from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cordis_memory import CognitiveStore, MemoryValidationError


class CognitiveStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.path = Path(self.tempdir.name) / "cognition.db"
        self.store = CognitiveStore(self.path)

    def tearDown(self) -> None:
        self.store.close()
        self.tempdir.cleanup()

    def test_records_any_live_coding_event_with_graph_relations(self) -> None:
        event = self.store.record_event(
            {
                "event_type": "tool_failed",
                "project_id": "alpha",
                "task_id": "task-1",
                "step_id": "step-2",
                "tool": "shell",
                "expected": "tests pass",
                "actual": "exit code 1",
                "error_class": "test_failure",
                "subject": "npm test",
            }
        )
        related = self.store.related(f"task:{event['task_id']}")
        self.assertEqual(event["event_type"], "tool_failed")
        self.assertEqual(related[0]["relation"], "observed")
        self.assertEqual(self.store.status()["node_count"], 3)

    def test_project_knowledge_does_not_leak_to_another_project(self) -> None:
        self.store.remember(
            kind="knowledge",
            subject="package manager",
            content="This project uses pnpm workspace.",
            scope="project",
            project_id="alpha",
            source_id="doc-alpha",
        )
        alpha = self.store.query(intent="package workspace", project_id="alpha")
        beta = self.store.query(intent="package workspace", project_id="beta")
        self.assertEqual(len(alpha["items"]), 1)
        self.assertEqual(beta["items"], [])
        self.assertEqual(beta["status"], "no_novel_cognition")

    def test_global_knowledge_is_available_across_projects(self) -> None:
        self.store.remember(
            kind="knowledge",
            subject="shell paths",
            content="Windows shell paths may require quoting when spaces are present.",
            scope="global",
            source_id="platform-doc",
        )
        result = self.store.query(intent="Windows path with spaces", project_id="alpha")
        self.assertEqual(result["items"][0]["scope"], "global")

    def test_pattern_requires_independent_sources_before_activation(self) -> None:
        first = self.store.observe_pattern(
            statement="The provider returns 429 during quota exhaustion.",
            subject="provider quota",
            scope="global",
            source_id="run-1",
        )
        duplicate = self.store.observe_pattern(
            statement="The provider returns 429 during quota exhaustion.",
            subject="provider quota",
            scope="global",
            source_id="run-1",
        )
        active = self.store.observe_pattern(
            statement="The provider returns 429 during quota exhaustion.",
            subject="provider quota",
            scope="global",
            source_id="run-2",
        )
        self.assertEqual(first["status"], "candidate")
        self.assertEqual(duplicate["source_count"], 1)
        self.assertEqual(active["status"], "active")
        self.assertEqual(active["source_count"], 2)

    def test_query_excludes_already_seen_ids(self) -> None:
        item = self.store.remember(
            kind="episode",
            subject="login timeout",
            content="Connection pool mismatch caused a login timeout.",
            scope="project",
            project_id="alpha",
            source_id="task-1",
        )
        result = self.store.query(
            intent="login timeout connection pool", project_id="alpha", exclude_ids=[item["id"]]
        )
        self.assertEqual(result["items"], [])
        self.assertEqual(result["status"], "no_novel_cognition")

    def test_persists_knowledge_and_graph_after_restart(self) -> None:
        item = self.store.remember(
            kind="knowledge",
            subject="database",
            content="The service uses PostgreSQL.",
            scope="project",
            project_id="alpha",
            source_id="repo-readme",
        )
        self.store.close()
        self.store = CognitiveStore(self.path)
        restored = self.store.get(item["id"])
        self.assertEqual(restored["content"], "The service uses PostgreSQL.")

    def test_rejects_project_scope_without_project_id(self) -> None:
        with self.assertRaises(MemoryValidationError):
            self.store.remember(
                kind="knowledge", subject="bad", content="bad", scope="project", source_id="test"
            )


if __name__ == "__main__":
    unittest.main()
