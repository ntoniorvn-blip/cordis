from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from cordis_memory import CognitiveStore, MemoryBackend, ingest
from cordis_memory.seeds import cross_provider_seeds


class MemoryBackendContractTests(unittest.TestCase):
    def test_cognitive_store_implements_memory_backend(self) -> None:
        self.assertTrue(issubclass(CognitiveStore, MemoryBackend))
        self.assertIn("remember", MemoryBackend.__abstractmethods__ - set())

    def test_cognitive_store_is_abstract(self) -> None:
        with self.assertRaises(TypeError):
            MemoryBackend()  # type: ignore[abstract]


class IngestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.store = CognitiveStore(self.root / "cognition.db")
        self.codex_dir = self.root / "codex-memories"
        self.codex_dir.mkdir()
        (self.codex_dir / "MEMORY.md").write_text(
            "# Working notes\n\n"
            "## User preferences\n\n- Always verify with observable evidence.\n\n"
            "## Reusable knowledge\n\n- Local state is the source of truth.\n",
            encoding="utf-8",
        )
        self.mne_db = self.root / "mnemosyne.db"
        connection = sqlite3.connect(self.mne_db)
        connection.executescript(
            """
            CREATE TABLE memories (
                id TEXT, content TEXT, source TEXT, scope TEXT, session_id TEXT,
                importance REAL, trust_weight REAL, veracity TEXT, status TEXT,
                degradation_tier TEXT, degradation_label TEXT, degradation_weight REAL,
                contaminated INTEGER, memory_kind TEXT, timestamp TEXT, created_at TEXT,
                updated_at TEXT, last_recalled TEXT
            );
            CREATE TABLE working_memory (
                id TEXT, content TEXT, source TEXT, scope TEXT, session_id TEXT,
                importance REAL, trust_weight REAL, veracity TEXT, status TEXT,
                degradation_tier TEXT, degradation_label TEXT, degradation_weight REAL,
                contaminated INTEGER, memory_kind TEXT, timestamp TEXT, created_at TEXT,
                updated_at TEXT, last_recalled TEXT, degraded_at TEXT, expires_at TEXT
            );
            CREATE TABLE episodic_memory (
                id TEXT, content TEXT, source TEXT, scope TEXT, session_id TEXT,
                importance REAL, trust_weight REAL, veracity TEXT, status TEXT,
                tier TEXT, degradation_tier TEXT, degradation_label TEXT,
                degradation_weight REAL, contaminated INTEGER, memory_kind TEXT,
                timestamp TEXT, created_at TEXT, updated_at TEXT, last_recalled TEXT,
                degraded_at TEXT
            );
            CREATE TABLE triples (
                id TEXT, subject TEXT, predicate TEXT, object TEXT,
                confidence REAL, source TEXT, valid_from TEXT, valid_until TEXT, created_at TEXT
            );
            """
        )
        connection.execute(
            "INSERT INTO memories VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "m1", "Codex uses deepseek-v4-flash by default", "stated", "session", None,
                0.8, 1.0, "stated", "active", 1, "hot", 1.0, 0, "memory",
                "2026-08-01T00:00:00", "2026-08-01T00:00:00", "2026-08-01T00:00:00", None,
            ),
        )
        connection.execute(
            "INSERT INTO episodic_memory VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "e1", "Switched provider and old Codex threads became invisible", "stated",
                "session", None, 0.7, 1.0, "stated", "active", "episode", 1, "hot", 1.0,
                0, "episode", "2026-08-02T00:00:00", "2026-08-02T00:00:00",
                "2026-08-02T00:00:00", None, None,
            ),
        )
        connection.execute(
            "INSERT INTO triples VALUES (?,?,?,?,?,?,?,?,?)",
            ("t1", "deepseek-v4-flash", "does_not_deliver", "subagent tasks", 0.9, "stated", None, None, "2026-08-02"),
        )
        connection.commit()
        connection.close()

    def tearDown(self) -> None:
        self.store.close()
        self.tempdir.cleanup()

    def test_ingest_imports_all_sources_and_is_idempotent(self) -> None:
        first = ingest(
            self.store,
            codex_memories_dir=self.codex_dir,
            mne_db=self.mne_db,
            include_seeds=True,
            include_codex=True,
            include_mne=True,
        )
        self.assertEqual(first["schema"], "cordis.ingest.v1")
        self.assertEqual(first["sources"]["seeds"]["added"], len(cross_provider_seeds()))
        self.assertEqual(first["sources"]["codex"]["added"], 2)
        self.assertEqual(first["sources"]["mne"]["added"], 2)
        self.assertEqual(first["sources"]["triples"]["added"], 1)

        second = ingest(
            self.store,
            codex_memories_dir=self.codex_dir,
            mne_db=self.mne_db,
            include_seeds=True,
            include_codex=True,
            include_mne=True,
        )
        self.assertEqual(second["total_added"], 0)
        self.assertGreater(second["total_skipped"], 0)

    def test_ingest_seeds_only_when_requested(self) -> None:
        result = ingest(
            self.store,
            codex_memories_dir=self.codex_dir,
            mne_db=self.mne_db,
            include_seeds=True,
            include_codex=False,
            include_mne=False,
        )
        self.assertEqual(result["sources"]["seeds"]["added"], len(cross_provider_seeds()))
        self.assertEqual(result["sources"]["codex"]["added"], 0)
        self.assertEqual(result["sources"]["mne"]["added"], 0)

    def test_seed_items_are_queryable(self) -> None:
        ingest(self.store, include_seeds=True, include_codex=False, include_mne=False)
        found = self.store.query(intent="DeepSeek 子代理 encrypted_content", scopes=("global",))
        subjects = [item["subject"] for item in found["items"]]
        self.assertTrue(any("子代理" in subject for subject in subjects))
        self.assertTrue(any("encrypted_content" in item["content"] for item in found["items"]))
