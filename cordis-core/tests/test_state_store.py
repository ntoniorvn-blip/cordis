from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cordis_core import CordisRuntime, SqliteStateStore, merge_documents


class MergeDocumentTests(unittest.TestCase):
    def test_dict_union_keeps_both_sides_and_overlay_wins_on_conflict(self) -> None:
        base = {"tasks": {"a": {"status": "open"}, "b": {"status": "open"}}, "updated_at": "old"}
        overlay = {"tasks": {"b": {"status": "finalized"}, "c": {"status": "open"}}, "updated_at": "new"}
        merged = merge_documents(base, overlay)
        self.assertEqual(set(merged["tasks"]), {"a", "b", "c"})
        self.assertEqual(merged["tasks"]["b"]["status"], "finalized")
        self.assertEqual(merged["updated_at"], "new")

    def test_list_union_by_id_keeps_other_process_episodes(self) -> None:
        base = {"episodes": [{"id": "ep-1", "lesson": "first"}, {"id": "ep-2", "lesson": "second"}]}
        overlay = {"episodes": [{"id": "ep-2", "lesson": "second-updated"}, {"id": "ep-3", "lesson": "third"}]}
        merged = merge_documents(base, overlay)
        lessons = {item["id"]: item["lesson"] for item in merged["episodes"]}
        self.assertEqual(set(lessons), {"ep-1", "ep-2", "ep-3"})
        self.assertEqual(lessons["ep-2"], "second-updated")

    def test_string_lists_dedupe_by_value_and_never_grow_on_repeated_saves(self) -> None:
        first = {"tasks": {"a": {"strategy": {"prefer": ["read_before_write", "prove"], "avoid": ["blind_retry"]}}}}
        second = {"tasks": {"a": {"strategy": {"prefer": ["read_before_write", "prove"], "avoid": ["blind_retry"]}}}}
        merged = merge_documents(first, second)
        self.assertEqual(merged["tasks"]["a"]["strategy"]["prefer"], ["read_before_write", "prove"])
        self.assertEqual(merged["tasks"]["a"]["strategy"]["avoid"], ["blind_retry"])
        for _ in range(50):
            merged = merge_documents(merged, second)
        self.assertEqual(len(merged["tasks"]["a"]["strategy"]["prefer"]), 2)
        self.assertEqual(len(merged["tasks"]["a"]["strategy"]["avoid"]), 1)


class SqliteStateStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.path = Path(self.tempdir.name) / "cordis-state.db"

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_load_has_no_filesystem_side_effect(self) -> None:
        store = SqliteStateStore(self.path, key="core")
        value = store.load({"schema": "x", "tasks": {}})
        self.assertFalse(self.path.exists())
        self.assertEqual(value["tasks"], {})

    def test_concurrent_saves_merge_instead_of_overwriting(self) -> None:
        first = SqliteStateStore(self.path, key="core")
        second = SqliteStateStore(self.path, key="core")
        try:
            first.save({"schema": "s", "tasks": {"a": {"status": "open"}}})
            second.save({"schema": "s", "tasks": {"b": {"status": "open"}}})
            final = SqliteStateStore(self.path, key="core")
            self.assertEqual(set(final.load({})["tasks"]), {"a", "b"})
            final.close()
        finally:
            first.close()
            second.close()

    def test_runtime_restart_reads_sqlite_state(self) -> None:
        path = self.path
        runtime = CordisRuntime(path)
        runtime.initialize()
        preflight = runtime.preflight(
            {"task": {"goal": "Persist across restart", "project_id": "sqlite-test", "stakes": "low"}, "complexity": 0.2}
        )
        task_id = preflight["task"]["id"]
        runtime.feedback(
            {
                "task_id": task_id,
                "outcome": "success",
                "evidence": [{"kind": "validation", "passed": True, "summary": "ok"}],
                "lesson": "SQLite survives restarts",
            }
        )
        restored = CordisRuntime(path)
        try:
            self.assertEqual(restored.status()["task_count"], 1)
            self.assertEqual(restored.status()["episode_count"], 1)
        finally:
            restored.close()
            runtime.close()
