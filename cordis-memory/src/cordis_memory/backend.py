"""Pluggable memory backend contract for CORDIS.

The default implementation is the SQLite :class:`CognitiveStore`.  Hosts or
plugins may provide alternate backends (MNE, Mem0, Hermes, ...) by
implementing this interface; the Runtime and Bridge only depend on the
contract, never on SQLite internals.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, Iterable, Mapping, Optional


class MemoryBackend(ABC):
    """Minimal contract shared by every CORDIS memory backend."""

    @abstractmethod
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
        """Upsert one graph node."""

    @abstractmethod
    def add_edge(
        self,
        *,
        from_id: str,
        relation: str,
        to_id: str,
        source_id: Optional[str] = None,
        confidence: float = 0.5,
    ) -> Dict[str, Any]:
        """Insert one graph edge, ignoring exact duplicates."""

    @abstractmethod
    def record_event(self, event: Mapping[str, Any]) -> Dict[str, Any]:
        """Store one live-coding event under the stable event protocol."""

    @abstractmethod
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
        """Persist one scoped cognitive item (episode/knowledge/pattern/...)."""

    @abstractmethod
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

    @abstractmethod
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
        """Return a small, project-safe cognitive snapshot without embeddings."""

    @abstractmethod
    def status(self) -> Dict[str, Any]:
        """Return observable counts for the backend."""

    @abstractmethod
    def close(self) -> None:
        """Release backend resources; the backend must not be used afterwards."""
