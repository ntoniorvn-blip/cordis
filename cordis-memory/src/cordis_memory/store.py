"""Small SQLite-backed cognitive store with provenance and graph relations."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional

from .backend import MemoryBackend


STORE_SCHEMA = "cordis.memory.v1"
VALID_SCOPES = {"conversation", "workflow", "project", "global"}
VALID_KINDS = {"event", "episode", "knowledge", "pattern", "capability", "principle"}
PATTERN_MIN_SOURCES = 2


class MemoryValidationError(ValueError):
    """Raised when the host breaks the cognitive-store contract."""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9_]{2,}|[\u4e00-\u9fff]{2}", text.lower()))


def _require_text(value: Any, field: str, limit: int = 2000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MemoryValidationError(f"{field} must be a non-empty string")
    return value.strip()[:limit]


class CognitiveStore(MemoryBackend):
    """SQLite store for task events, scoped knowledge, patterns, nodes and edges."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(str(self.path), check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        with self._lock:
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.execute("PRAGMA journal_mode = WAL")
            self._create_schema()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def _create_schema(self) -> None:
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS memory_items (
                id TEXT PRIMARY KEY,
                scope TEXT NOT NULL,
                project_id TEXT,
                conversation_id TEXT,
                task_id TEXT,
                kind TEXT NOT NULL,
                subject TEXT NOT NULL,
                content TEXT NOT NULL,
                confidence REAL NOT NULL DEFAULT 0.5,
                source_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_verified_at TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS idx_memory_scope_project
                ON memory_items(scope, project_id, kind, status);
            CREATE INDEX IF NOT EXISTS idx_memory_task ON memory_items(task_id);

            CREATE TABLE IF NOT EXISTS memory_sources (
                item_id TEXT NOT NULL REFERENCES memory_items(id) ON DELETE CASCADE,
                source_id TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY(item_id, source_id)
            );

            CREATE TABLE IF NOT EXISTS graph_nodes (
                id TEXT PRIMARY KEY,
                type TEXT NOT NULL,
                scope TEXT NOT NULL,
                project_id TEXT,
                label TEXT NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_node_scope_project ON graph_nodes(scope, project_id, type);

            CREATE TABLE IF NOT EXISTS graph_edges (
                id TEXT PRIMARY KEY,
                from_id TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
                relation TEXT NOT NULL,
                to_id TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
                confidence REAL NOT NULL DEFAULT 0.5,
                source_id TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(from_id, relation, to_id, source_id)
            );
            CREATE INDEX IF NOT EXISTS idx_edge_from ON graph_edges(from_id, relation);
            CREATE INDEX IF NOT EXISTS idx_edge_to ON graph_edges(to_id, relation);
            """
        )
        self._connection.commit()

    @staticmethod
    def _scope(scope: Any, project_id: Optional[str]) -> str:
        if scope not in VALID_SCOPES:
            raise MemoryValidationError("scope must be conversation, workflow, project, or global")
        if scope == "project" and not project_id:
            raise MemoryValidationError("project scope requires project_id")
        return str(scope)

    @staticmethod
    def _project_id(value: Any) -> Optional[str]:
        if value is None:
            return None
        return _require_text(value, "project_id", 200)

    def add_node(
        self,
        *,
        node_type: str,
        label: str,
        scope: str = "global",
        project_id: Optional[str] = None,
        node_id: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        project_id = self._project_id(project_id)
        scope = self._scope(scope, project_id)
        node_type = _require_text(node_type, "node_type", 100)
        label = _require_text(label, "label")
        node_id = node_id or f"node-{uuid.uuid4().hex[:12]}"
        now = _now()
        payload = json.dumps(dict(metadata or {}), ensure_ascii=False, sort_keys=True)
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO graph_nodes(id, type, scope, project_id, label, metadata_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    type=excluded.type, scope=excluded.scope, project_id=excluded.project_id,
                    label=excluded.label, metadata_json=excluded.metadata_json, updated_at=excluded.updated_at
                """,
                (node_id, node_type, scope, project_id, label, payload, now, now),
            )
            self._connection.commit()
        return {"id": node_id, "type": node_type, "scope": scope, "project_id": project_id, "label": label}

    def add_edge(
        self,
        *,
        from_id: str,
        relation: str,
        to_id: str,
        source_id: Optional[str] = None,
        confidence: float = 0.5,
    ) -> Dict[str, Any]:
        from_id = _require_text(from_id, "from_id", 200)
        to_id = _require_text(to_id, "to_id", 200)
        relation = _require_text(relation, "relation", 100)
        if not isinstance(confidence, (float, int)):
            raise MemoryValidationError("confidence must be numeric")
        confidence = max(0.0, min(1.0, float(confidence)))
        source_id = _require_text(source_id, "source_id", 500) if source_id else None
        edge_id = f"edge-{uuid.uuid4().hex[:12]}"
        with self._lock:
            cursor = self._connection.execute(
                """
                INSERT OR IGNORE INTO graph_edges(id, from_id, relation, to_id, confidence, source_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (edge_id, from_id, relation, to_id, confidence, source_id, _now()),
            )
            self._connection.commit()
            inserted = bool(cursor.rowcount)
        return {
            "id": edge_id if inserted else None,
            "from_id": from_id,
            "relation": relation,
            "to_id": to_id,
            "inserted": inserted,
        }

    def record_event(self, event: Mapping[str, Any]) -> Dict[str, Any]:
        """Store any live-coding event under one stable event protocol."""
        if not isinstance(event, Mapping):
            raise MemoryValidationError("event must be an object")
        event_type = _require_text(event.get("event_type"), "event_type", 100)
        project_id = self._project_id(event.get("project_id"))
        task_id = _require_text(event.get("task_id"), "task_id", 200)
        scope = self._scope(event.get("scope", "workflow"), project_id)
        subject = _require_text(event.get("subject", event_type), "subject", 500)
        actual = _require_text(event.get("actual", event.get("summary", event_type)), "actual")
        item_id = event.get("id") if isinstance(event.get("id"), str) else f"event-{uuid.uuid4().hex[:12]}"
        now = _now()
        metadata = {
            key: event[key]
            for key in ("plan_id", "step_id", "tool", "model", "environment", "expected", "error_class", "uri")
            if key in event
        }
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO memory_items(
                    id, scope, project_id, conversation_id, task_id, kind, subject, content,
                    confidence, source_count, status, created_at, updated_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, 'event', ?, ?, 1.0, 1, 'active', ?, ?, ?)
                """,
                (
                    item_id,
                    scope,
                    project_id,
                    event.get("conversation_id"),
                    task_id,
                    subject,
                    actual,
                    now,
                    now,
                    json.dumps(metadata, ensure_ascii=False, sort_keys=True),
                ),
            )
            self._connection.commit()
        event_node = self.add_node(
            node_type="Event", label=f"{event_type}: {subject}", scope=scope, project_id=project_id, node_id=item_id, metadata=metadata
        )
        task_node = self.add_node(
            node_type="Task", label=task_id, scope="project" if project_id else "global", project_id=project_id, node_id=f"task:{task_id}"
        )
        self.add_edge(from_id=task_node["id"], relation="observed", to_id=event_node["id"], source_id=item_id, confidence=1.0)
        if isinstance(event.get("tool"), str) and event["tool"].strip():
            tool_node = self.add_node(node_type="Tool", label=event["tool"], scope="global", node_id=f"tool:{event['tool'].strip().lower()}")
            self.add_edge(from_id=event_node["id"], relation="used", to_id=tool_node["id"], source_id=item_id)
        return {"id": item_id, "event_type": event_type, "task_id": task_id, "project_id": project_id}

    def remember(
        self,
        *,
        kind: str,
        subject: str,
        content: str,
        scope: str,
        project_id: Optional[str] = None,
        task_id: Optional[str] = None,
        source_id: Optional[str] = None,
        evidence: Optional[Mapping[str, Any]] = None,
        confidence: float = 0.5,
        metadata: Optional[Mapping[str, Any]] = None,
        status: str = "active",
    ) -> Dict[str, Any]:
        if kind not in VALID_KINDS - {"event"}:
            raise MemoryValidationError("kind must be episode, knowledge, pattern, capability, or principle")
        project_id = self._project_id(project_id)
        scope = self._scope(scope, project_id)
        subject = _require_text(subject, "subject", 500)
        content = _require_text(content, "content")
        if task_id is not None:
            task_id = _require_text(task_id, "task_id", 200)
        if source_id is not None:
            source_id = _require_text(source_id, "source_id", 500)
        if not isinstance(confidence, (int, float)):
            raise MemoryValidationError("confidence must be numeric")
        if status not in {"active", "candidate", "retired"}:
            raise MemoryValidationError("status must be active, candidate, or retired")
        confidence = max(0.0, min(1.0, float(confidence)))
        item_id = f"mem-{uuid.uuid4().hex[:12]}"
        now = _now()
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO memory_items(
                    id, scope, project_id, task_id, kind, subject, content, confidence,
                    source_count, status, created_at, updated_at, last_verified_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id, scope, project_id, task_id, kind, subject, content, confidence,
                    1 if source_id else 0, status, now, now, now if source_id else None,
                    json.dumps(dict(metadata or {}), ensure_ascii=False, sort_keys=True),
                ),
            )
            if source_id:
                self._connection.execute(
                    "INSERT INTO memory_sources(item_id, source_id, evidence_json, created_at) VALUES (?, ?, ?, ?)",
                    (item_id, source_id, json.dumps(dict(evidence or {}), ensure_ascii=False, sort_keys=True), now),
                )
            self._connection.commit()
        self.add_node(node_type=kind.title(), label=subject, scope=scope, project_id=project_id, node_id=item_id, metadata=metadata)
        return self.get(item_id) or {}

    def observe_pattern(
        self,
        *,
        statement: str,
        subject: str,
        scope: str,
        source_id: str,
        project_id: Optional[str] = None,
        evidence: Optional[Mapping[str, Any]] = None,
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Promote a repeated independently sourced observation to a Pattern."""
        project_id = self._project_id(project_id)
        scope = self._scope(scope, project_id)
        statement = _require_text(statement, "statement")
        subject = _require_text(subject, "subject", 500)
        source_id = _require_text(source_id, "source_id", 500)
        with self._lock:
            row = self._connection.execute(
                """
                SELECT * FROM memory_items
                WHERE kind='pattern' AND scope=? AND COALESCE(project_id, '')=COALESCE(?, '')
                  AND subject=? AND content=?
                """,
                (scope, project_id, subject, statement),
            ).fetchone()
            if not row:
                return self.remember(
                    kind="pattern", subject=subject, content=statement, scope=scope, project_id=project_id,
                    source_id=source_id, evidence=evidence, confidence=0.35, status="candidate",
                    metadata={**dict(metadata or {}), "candidate": True},
                )
            existing_source = self._connection.execute(
                "SELECT 1 FROM memory_sources WHERE item_id=? AND source_id=?", (row["id"], source_id)
            ).fetchone()
            if not existing_source:
                self._connection.execute(
                    "INSERT INTO memory_sources(item_id, source_id, evidence_json, created_at) VALUES (?, ?, ?, ?)",
                    (row["id"], source_id, json.dumps(dict(evidence or {}), ensure_ascii=False, sort_keys=True), _now()),
                )
            source_count = self._connection.execute(
                "SELECT COUNT(*) AS count FROM memory_sources WHERE item_id=?", (row["id"],)
            ).fetchone()["count"]
            confidence = min(0.95, 0.35 + 0.15 * source_count)
            status = "active" if source_count >= PATTERN_MIN_SOURCES else "candidate"
            self._connection.execute(
                """UPDATE memory_items SET source_count=?, confidence=?, status=?, updated_at=?,
                   last_verified_at=? WHERE id=?""",
                (source_count, confidence, status, _now(), _now(), row["id"]),
            )
            self._connection.commit()
        return self.get(row["id"]) or {}

    def get(self, item_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._connection.execute("SELECT * FROM memory_items WHERE id=?", (item_id,)).fetchone()
        return self._item(row) if row else None

    def find_existing(
        self,
        *,
        kind: str,
        subject: str,
        content: str,
        scope: str,
        project_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Return an exact-match cognitive item, used by importers for dedup."""
        project_id = self._project_id(project_id)
        scope = self._scope(scope, project_id)
        kind = _require_text(kind, "kind", 50)
        subject = _require_text(subject, "subject", 500)
        content = _require_text(content, "content")
        with self._lock:
            row = self._connection.execute(
                """
                SELECT * FROM memory_items
                WHERE kind=? AND scope=? AND COALESCE(project_id, '')=COALESCE(?, '')
                  AND subject=? AND content=?
                """,
                (kind, scope, project_id, subject, content),
            ).fetchone()
        return self._item(row) if row else None

    @staticmethod
    def _item(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"], "scope": row["scope"], "project_id": row["project_id"],
            "conversation_id": row["conversation_id"], "task_id": row["task_id"], "kind": row["kind"],
            "subject": row["subject"], "content": row["content"], "confidence": round(float(row["confidence"]), 3),
            "source_count": int(row["source_count"]), "status": row["status"], "created_at": row["created_at"],
            "updated_at": row["updated_at"], "last_verified_at": row["last_verified_at"],
            "metadata": json.loads(row["metadata_json"]),
        }

    def query(
        self,
        *,
        intent: str,
        project_id: Optional[str] = None,
        scopes: Iterable[str] = ("project", "global"),
        kinds: Iterable[str] = ("episode", "knowledge", "pattern", "capability", "principle"),
        exclude_ids: Iterable[str] = (),
        limit: int = 3,
    ) -> Dict[str, Any]:
        """Retrieve a small, project-safe cognitive snapshot without embeddings."""
        intent = _require_text(intent, "intent")
        project_id = self._project_id(project_id)
        scopes = list(scopes)
        kinds = list(kinds)
        if not scopes or any(scope not in VALID_SCOPES for scope in scopes):
            raise MemoryValidationError("scopes must name valid memory scopes")
        if not kinds or any(kind not in VALID_KINDS - {"event"} for kind in kinds):
            raise MemoryValidationError("kinds must name valid memory kinds")
        limit = max(1, min(20, int(limit)))
        excluded = {str(item) for item in exclude_ids}
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM memory_items WHERE kind IN ({}) AND status IN ('active', 'candidate')".format(
                    ",".join("?" for _ in kinds)
                ),
                kinds,
            ).fetchall()
        intent_tokens = _tokens(intent)
        ranked = []
        for row in rows:
            item = self._item(row)
            if item["id"] in excluded or item["scope"] not in scopes:
                continue
            if item["scope"] == "project" and item["project_id"] != project_id:
                continue
            if item["scope"] in {"conversation", "workflow"}:
                continue
            haystack = _tokens(f"{item['subject']} {item['content']}")
            overlap = len(intent_tokens & haystack)
            scope_bonus = 0.10 if item["scope"] == "project" and item["project_id"] == project_id else 0.0
            score = overlap + scope_bonus + item["confidence"] * 0.25 + min(item["source_count"], 4) * 0.03
            if overlap or item["scope"] == "project":
                item["relevance"] = round(score, 3)
                ranked.append(item)
        ranked.sort(key=lambda item: (item["relevance"], item["updated_at"]), reverse=True)
        items = ranked[:limit]
        return {
            "schema": STORE_SCHEMA,
            "items": items,
            "status": "ok" if items else "no_novel_cognition",
            "excluded_ids": sorted(excluded),
        }

    def related(self, node_id: str, depth: int = 1, limit: int = 20) -> list[Dict[str, Any]]:
        node_id = _require_text(node_id, "node_id", 200)
        depth = max(1, min(2, int(depth)))
        limit = max(1, min(50, int(limit)))
        with self._lock:
            rows = self._connection.execute(
                """
                WITH RECURSIVE walk(id, relation, other_id, level) AS (
                    SELECT from_id, relation, to_id, 1 FROM graph_edges WHERE from_id=?
                    UNION ALL
                    SELECT to_id, relation, from_id, 1 FROM graph_edges WHERE to_id=?
                    UNION ALL
                    SELECT e.from_id, e.relation, e.to_id, walk.level + 1
                    FROM graph_edges e JOIN walk ON e.from_id = walk.other_id
                    WHERE walk.level < ?
                )
                SELECT walk.relation, walk.other_id, walk.level, n.type, n.label, n.scope, n.project_id
                FROM walk JOIN graph_nodes n ON n.id=walk.other_id LIMIT ?
                """,
                (node_id, node_id, depth, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def status(self) -> Dict[str, Any]:
        with self._lock:
            counts = self._connection.execute(
                "SELECT kind, scope, status, COUNT(*) AS count FROM memory_items GROUP BY kind, scope, status"
            ).fetchall()
            nodes = self._connection.execute("SELECT COUNT(*) AS count FROM graph_nodes").fetchone()["count"]
            edges = self._connection.execute("SELECT COUNT(*) AS count FROM graph_edges").fetchone()["count"]
        return {"schema": STORE_SCHEMA, "memory_counts": [dict(row) for row in counts], "node_count": nodes, "edge_count": edges}
