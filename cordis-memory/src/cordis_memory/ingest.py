"""One-time and repeatable import of external cognition into CORDIS.

Sources are read-only views over existing assets:
  - Codex curated memory files (~/.codex/memories/*.md)
  - Hermes Mnemosyne SQLite (direct read; MNE dashboard HTTP is not needed)
  - bundled cross-provider seed items (cordis_memory.seeds)

Ingest is idempotent: exact-match items already present in the store are
skipped, so running it again never duplicates cognition.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional

from .backend import MemoryBackend
from .seeds import cross_provider_seeds


INGEST_SCHEMA = "cordis.ingest.v1"


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _cell(row: sqlite3.Row, name: str) -> Any:
    return row[name] if name in row.keys() else None


def _cap(text: str, limit: int) -> str:
    return text[:limit]


def _heading_kind(heading: str, source_name: str) -> str:
    lowered = f"{heading} {source_name}".lower()
    if "user preference" in lowered or "user profile" in lowered:
        return "principle"
    if "reusable knowledge" in lowered or "general tips" in lowered:
        return "knowledge"
    if "raw" in source_name.lower():
        return "episode"
    return "knowledge"


def _split_markdown_sections(text: str) -> List[Mapping[str, str]]:
    """Split a markdown file into (title, body) sections by '## ' headers."""
    sections: List[Mapping[str, str]] = []
    matches = list(re.finditer(r"^## (.+)$", text, flags=re.MULTILINE))
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        sections.append({"title": match.group(1).strip(), "body": body})
    if not sections and text.strip():
        first_line = text.strip().splitlines()[0]
        sections.append({"title": first_line.lstrip("# ").strip(), "body": text.strip()})
    return sections


def iter_codex_memory_files(memories_dir: Optional[Path] = None) -> Iterator[Mapping[str, Any]]:
    """Yield knowledge/episode items parsed from Codex curated memory files."""
    base = Path(memories_dir) if memories_dir is not None else Path.home() / ".codex" / "memories"
    if not base.exists():
        return
    for name in ("MEMORY.md", "memory_summary.md", "raw_memories.md"):
        path = base / name
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for index, section in enumerate(_split_markdown_sections(text), start=1):
            title = _cap(section["title"], 500)
            body = _cap(f"{title}\n\n{section['body']}", 2000)
            if not body:
                continue
            yield {
                "kind": _heading_kind(title, name),
                "subject": title,
                "content": body,
                "scope": "global",
                "source_id": f"codex-memory:{name}:{index}",
                "confidence": 0.8,
                "metadata": {"source_file": name, "source_section": title, "imported_at": _now()},
            }


def _now() -> str:
    import time

    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _mne_candidate_paths() -> List[Path]:
    candidates: List[Path] = []
    env = os.environ.get("MNEMOSYNE_DB_PATH") or os.environ.get("MNEMOSYNE_DB")
    if env:
        candidates.append(Path(env))
    hermes_home = os.environ.get("HERMES_HOME")
    if hermes_home:
        candidates.append(Path(hermes_home) / "mnemosyne" / "data" / "mnemosyne.db")
        candidates.append(Path(hermes_home) / "mnemosyne.db")
    candidates.append(Path.home() / ".hermes" / "mnemosyne" / "data" / "mnemosyne.db")
    candidates.append(Path.home() / ".mnemosyne" / "mnemosyne.db")
    candidates.append(Path.home() / "AppData" / "Local" / "hermes" / "mnemosyne" / "data" / "mnemosyne.db")
    return candidates


def _find_mne_db(mne_db: Optional[Path]) -> Optional[Path]:
    if mne_db is not None:
        return mne_db if mne_db.exists() else None
    for candidate in _mne_candidate_paths():
        if candidate.exists():
            return candidate
    return None


def _open_readonly(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _mne_confidence(row: sqlite3.Row) -> float:
    try:
        value = float(row["importance"])
    except (TypeError, ValueError):
        return 0.5
    return max(0.0, min(1.0, value))


def _entity_id(label: str) -> str:
    digest = hashlib.sha1(label.strip().lower().encode("utf-8")).hexdigest()[:12]
    return f"mne:ent:{digest}"


def iter_mne_memories(mne_db: Optional[Path] = None) -> Iterator[Mapping[str, Any]]:
    """Yield knowledge/episode items read directly from a Mnemosyne SQLite."""
    path = _find_mne_db(mne_db)
    if path is None:
        return
    connection = _open_readonly(path)
    try:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        for table, kind in (("memories", "knowledge"), ("working_memory", "knowledge"), ("episodic_memory", "episode")):
            if table not in tables:
                continue
            for row in connection.execute(f"SELECT * FROM {table}"):
                content = _text(row["content"])
                if not content:
                    continue
                yield {
                    "kind": kind,
                    "subject": _cap(content.replace("\n", " "), 500),
                    "content": _cap(content, 2000),
                    "scope": "global",
                    "source_id": f"mne:{table}:{_text(row['id'])}",
                    "confidence": _mne_confidence(row),
                    "metadata": {
                        "source": "mne",
                        "table": table,
                        "mne_id": _text(row["id"]),
                        "scope": _text(_cell(row, "scope")),
                        "veracity": _text(_cell(row, "veracity")),
                        "memory_kind": _text(_cell(row, "memory_kind")),
                        "timestamp": _text(_cell(row, "timestamp")),
                        "imported_at": _now(),
                    },
                }
    finally:
        connection.close()


def iter_mne_triples(mne_db: Optional[Path] = None) -> Iterator[Mapping[str, Any]]:
    """Yield (subject, predicate, object) triples for the CORDIS graph."""
    path = _find_mne_db(mne_db)
    if path is None:
        return
    connection = _open_readonly(path)
    try:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "triples" not in tables:
            return
        for row in connection.execute("SELECT * FROM triples"):
            subject = _text(row["subject"])
            predicate = _text(row["predicate"])
            obj = _text(row["object"])
            if not (subject and predicate and obj):
                continue
            try:
                confidence = float(row["confidence"])
            except (TypeError, ValueError):
                confidence = 0.5
            yield {
                "subject": _cap(subject, 500),
                "predicate": _cap(predicate, 100),
                "object": _cap(obj, 500),
                "confidence": max(0.0, min(1.0, confidence)),
                "source_id": f"mne:triples:{_text(row['id'])}",
            }
    finally:
        connection.close()


def ingest(
    store: MemoryBackend,
    *,
    codex_memories_dir: Optional[Path] = None,
    mne_db: Optional[Path] = None,
    include_seeds: bool = True,
    include_codex: bool = True,
    include_mne: bool = True,
) -> Dict[str, Any]:
    """Import selected sources into the store; exact duplicates are skipped."""
    stats: Dict[str, Dict[str, int]] = {
        "seeds": {"added": 0, "skipped": 0},
        "codex": {"added": 0, "skipped": 0},
        "mne": {"added": 0, "skipped": 0},
        "triples": {"added": 0, "skipped": 0},
    }
    mne_db_path = _find_mne_db(mne_db)

    def _add(item: Mapping[str, Any], key: str) -> None:
        if store.find_existing(
            kind=item["kind"],
            subject=item["subject"],
            content=item["content"],
            scope=item["scope"],
            project_id=item.get("project_id"),
        ):
            stats[key]["skipped"] += 1
            return
        store.remember(
            kind=item["kind"],
            subject=item["subject"],
            content=item["content"],
            scope=item["scope"],
            project_id=item.get("project_id"),
            task_id=item.get("task_id"),
            source_id=item.get("source_id"),
            evidence=item.get("evidence"),
            confidence=item.get("confidence", 0.5),
            metadata=item.get("metadata"),
        )
        stats[key]["added"] += 1

    if include_seeds:
        for item in cross_provider_seeds():
            _add(item, "seeds")

    if include_codex:
        for item in iter_codex_memory_files(codex_memories_dir):
            _add(item, "codex")

    if include_mne:
        for item in iter_mne_memories(mne_db_path):
            _add(item, "mne")
        for triple in iter_mne_triples(mne_db_path):
            subject_node = store.add_node(
                node_type="Entity",
                label=triple["subject"],
                scope="global",
                node_id=_entity_id(triple["subject"]),
            )
            object_node = store.add_node(
                node_type="Entity",
                label=triple["object"],
                scope="global",
                node_id=_entity_id(triple["object"]),
            )
            edge = store.add_edge(
                from_id=subject_node["id"],
                relation=triple["predicate"],
                to_id=object_node["id"],
                source_id=triple["source_id"],
                confidence=triple["confidence"],
            )
            if edge.get("id"):
                stats["triples"]["added"] += 1
            else:
                stats["triples"]["skipped"] += 1

    total_added = sum(stats[key]["added"] for key in stats)
    total_skipped = sum(stats[key]["skipped"] for key in stats)
    return {
        "schema": INGEST_SCHEMA,
        "sources": stats,
        "total_added": total_added,
        "total_skipped": total_skipped,
        "mne_db": str(mne_db_path) if mne_db_path else None,
    }
