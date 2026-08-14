"""SQLite-backed state store with merge-on-save for multi-process safety.

Each long-lived CORDIS process keeps its own in-memory snapshot and writes the
whole document back on every mutation.  Storing that document as one SQLite
row makes writes serialized (``BEGIN IMMEDIATE``), and merging the incoming
snapshot with the latest persisted document before writing prevents
whole-document overwrites from erasing another process's newer entries.
"""

from __future__ import annotations

import copy
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Mapping


STATE_DOC_SCHEMA = "cordis.state-doc.v1"


class StateStoreError(ValueError):
    """Raised when the SQLite state store cannot load or save a document."""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _item_identity(value: Any) -> tuple[str, Any]:
    """Stable identity for list items: prefer an ``id`` field when present."""
    if isinstance(value, dict) and isinstance(value.get("id"), str):
        return ("id", value["id"])
    if value is None or isinstance(value, (str, int, float, bool)):
        return ("value", value)
    if isinstance(value, dict):
        return ("dict", json.dumps(value, sort_keys=True, ensure_ascii=False))
    if isinstance(value, list):
        return ("list", json.dumps(value, sort_keys=True, ensure_ascii=False))
    return ("ordinal", id(value))


def merge_documents(base: Any, overlay: Any) -> Any:
    """Merge two JSON documents without dropping either side's newer entries.

    Dicts are merged recursively (overlay wins on the same key); lists are
    merged by item identity (overlay wins on the same id).  Scalars always
    take the overlay value.
    """
    if isinstance(base, dict) and isinstance(overlay, dict):
        merged: Dict[str, Any] = {}
        for key, value in base.items():
            merged[key] = copy.deepcopy(value)
        for key, value in overlay.items():
            if key in merged and isinstance(merged[key], (dict, list)) and isinstance(value, (dict, list)):
                merged[key] = merge_documents(merged[key], value)
            else:
                merged[key] = copy.deepcopy(value)
        return merged
    if isinstance(base, list) and isinstance(overlay, list):
        items: Dict[tuple[str, Any], Any] = {}
        for item in base:
            items[_item_identity(item)] = copy.deepcopy(item)
        for item in overlay:
            items[_item_identity(item)] = copy.deepcopy(item)
        return list(items.values())
    return copy.deepcopy(overlay)


class SqliteStateStore:
    """One JSON document per key inside a shared SQLite file.

    ``load`` never touches the filesystem when the database does not exist, so
    constructing a runtime has no side effects.  ``save`` serializes writers
    across processes with ``BEGIN IMMEDIATE`` and merges with the latest
    persisted document before writing, which makes concurrent processes safe.
    """

    def __init__(self, path: str | Path, *, key: str = "core"):
        self.path = Path(path)
        self.key = key
        self._connection: sqlite3.Connection | None = None
        self._lock = threading.RLock()

    def _connect(self) -> sqlite3.Connection:
        if self._connection is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(str(self.path), check_same_thread=False)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA busy_timeout=10000")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS state_docs (
                    key TEXT PRIMARY KEY,
                    doc_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.commit()
            self._connection = connection
        return self._connection

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    def _read_doc(self, connection: sqlite3.Connection) -> str | None:
        row = connection.execute(
            "SELECT doc_json FROM state_docs WHERE key=?", (self.key,)
        ).fetchone()
        return row["doc_json"] if row else None

    def load(self, default: Mapping[str, Any]) -> Dict[str, Any]:
        """Return the persisted document, or a deep copy of ``default``."""
        if not self.path.exists():
            return copy.deepcopy(dict(default))
        connection = self._connect()
        with self._lock:
            raw = self._read_doc(connection)
        if raw is None:
            return copy.deepcopy(dict(default))
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as error:
            raise StateStoreError(f"cannot load CORDIS state from {self.path}: {error}") from error
        if not isinstance(value, dict):
            raise StateStoreError(f"CORDIS state document for key {self.key!r} must be an object")
        return value

    def save(self, state: Mapping[str, Any], *, merge: bool = True) -> None:
        """Write inside a transaction, optionally merging with the latest document.

        ``merge=True`` (default) unions with the latest persisted document so a
        process never erases another process's newer entries.  Callers that
        compute an authoritative document from the latest state (for example
        focus, which tracks explicit task removals) pass ``merge=False``.
        """
        connection = self._connect()
        with self._lock:
            connection.execute("BEGIN IMMEDIATE")
            try:
                raw = self._read_doc(connection)
                latest = json.loads(raw) if raw is not None else None
                payload = dict(state)
                if merge and isinstance(latest, dict):
                    payload = merge_documents(latest, payload)
                payload["updated_at"] = _now()
                connection.execute(
                    """
                    INSERT INTO state_docs(key, doc_json, updated_at) VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        doc_json=excluded.doc_json, updated_at=excluded.updated_at
                    """,
                    (self.key, json.dumps(payload, ensure_ascii=False, sort_keys=True), payload["updated_at"]),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def initialize(self, default: Mapping[str, Any]) -> None:
        """Materialize the default document for this key."""
        self.save(default)

    def export_json(self, path: str | Path) -> Path:
        """Write the current document as a human-readable JSON snapshot."""
        value = self.load({})
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
        return target
