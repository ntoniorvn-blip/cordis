"""Typed host lifecycle adapter for CORDIS Runtime.

This module is intentionally model- and transport-neutral.  A host integration
(CLI, MCP bridge, IDE extension, or agent runtime) owns task creation and sends
typed facts about what it observed.  The managed session translates those facts
into CORDIS observations and evidence-bound feedback, so an LLM never needs to
construct the low-level lifecycle calls itself.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, Mapping, Optional

from .runtime import CordisHostRuntime, RuntimeValidationError


MANAGED_SESSION_SCHEMA = "cordis.managed-session.v1"


class ManagedSessionError(ValueError):
    """Raised when a host sends an invalid or out-of-order lifecycle event."""


_EVENT_TYPES = {
    "tool_succeeded": {"event_type": "tool_succeeded", "evidence_kind": "tool", "passed": True},
    "tool_failed": {"event_type": "tool_failed", "evidence_kind": "tool", "passed": False},
    "test_passed": {"event_type": "test_passed", "evidence_kind": "test", "passed": True},
    "test_failed": {"event_type": "test_failed", "evidence_kind": "test", "passed": False},
    "verification_passed": {
        "event_type": "verification_passed",
        "evidence_kind": "verification",
        "passed": True,
    },
    "verification_failed": {
        "event_type": "verification_failed",
        "evidence_kind": "verification",
        "passed": False,
    },
}
_EVENT_METADATA = ("id", "tool", "model", "environment", "expected", "error_class", "uri", "conversation_id")


class CordisManagedSession:
    """Own one host task from preflight through evidence-bound closure.

    The host supplies the initial task payload once, then records events such
    as ``test_passed`` and ``tool_failed``.  CORDIS owns the conversion to its
    canonical event protocol and derives the final outcome from acceptance
    evidence.  This deliberately does not call a model or execute a tool.
    """

    def __init__(self, runtime: CordisHostRuntime):
        if not isinstance(runtime, CordisHostRuntime):
            raise ManagedSessionError("runtime must be a CordisHostRuntime")
        self.runtime = runtime
        self._task_id: Optional[str] = None
        self._required_acceptance_ids: set[str] = set()
        self._known_acceptance_ids: set[str] = set()
        self._evidence: list[Dict[str, Any]] = []
        self._status = "new"

    @property
    def task_id(self) -> Optional[str]:
        """The active CORDIS task ID, or ``None`` before start."""
        return self._task_id

    @property
    def status(self) -> str:
        """One of ``new``, ``active``, or ``closed``."""
        return self._status

    def start(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Create the CORDIS task and retain its declared acceptance contract."""
        if self._status != "new":
            raise ManagedSessionError("managed session can only be started once")
        if not isinstance(payload, Mapping):
            raise ManagedSessionError("task payload must be an object")

        result = self.runtime.begin(payload)
        task_id = result.get("task_id")
        criteria = result.get("cognitive_ir", {}).get("verification", {}).get("acceptance_evidence", [])
        if not isinstance(task_id, str) or not task_id or not isinstance(criteria, list):
            raise ManagedSessionError("runtime returned an invalid task contract")

        known: set[str] = set()
        required: set[str] = set()
        for criterion in criteria:
            if not isinstance(criterion, Mapping) or not isinstance(criterion.get("id"), str):
                raise ManagedSessionError("runtime returned an invalid acceptance criterion")
            criterion_id = criterion["id"]
            known.add(criterion_id)
            if criterion.get("required"):
                required.add(criterion_id)

        self._task_id = task_id
        self._known_acceptance_ids = known
        self._required_acceptance_ids = required
        self._status = "active"
        result["managed_session"] = {
            "schema": MANAGED_SESSION_SCHEMA,
            "status": self._status,
            "task_id": task_id,
            "required_acceptance_ids": sorted(required),
        }
        return result

    def record(self, event: Mapping[str, Any]) -> Dict[str, Any]:
        """Translate one typed host event into an observation and evidence item.

        Supported event types are tool/test/verification pass and failure.
        ``note`` is supported for observable context that is not evidence.  An
        event may bind evidence to one declared acceptance ID.
        """
        self._require_active()
        if not isinstance(event, Mapping):
            raise ManagedSessionError("host event must be an object")
        event_type = event.get("type")
        summary = event.get("summary")
        if not isinstance(event_type, str) or not event_type.strip():
            raise ManagedSessionError("host event.type is required")
        if not isinstance(summary, str) or not summary.strip():
            raise ManagedSessionError("host event.summary is required")
        event_type = event_type.strip()
        acceptance_id = event.get("acceptance_id")
        if acceptance_id is not None:
            if not isinstance(acceptance_id, str) or not acceptance_id.strip():
                raise ManagedSessionError("host event.acceptance_id must be a non-empty string")
            acceptance_id = acceptance_id.strip()
            if acceptance_id not in self._known_acceptance_ids:
                raise ManagedSessionError("host event references an unknown acceptance criterion")

        if event_type == "note":
            if acceptance_id is not None:
                raise ManagedSessionError("note events cannot satisfy an acceptance criterion")
            observed = self._observe(event_type="note", subject=str(event.get("subject") or "host note"), summary=summary, event=event)
            return {"schema": MANAGED_SESSION_SCHEMA, "observation": observed, "evidence": None}

        definition = _EVENT_TYPES.get(event_type)
        if not definition:
            supported = ", ".join(sorted([*_EVENT_TYPES, "note"]))
            raise ManagedSessionError(f"host event.type must be one of: {supported}")

        observed = self._observe(
            event_type=definition["event_type"],
            subject=str(event.get("subject") or event_type),
            summary=summary,
            event=event,
        )
        evidence: Dict[str, Any] = {
            "kind": definition["evidence_kind"],
            "summary": summary.strip()[:1000],
            "passed": definition["passed"],
        }
        if acceptance_id is not None:
            evidence["acceptance_id"] = acceptance_id
        if isinstance(event.get("uri"), str) and event["uri"].strip():
            evidence["uri"] = event["uri"].strip()[:2000]
        if isinstance(event.get("id"), str) and event["id"].strip():
            evidence["source_id"] = event["id"].strip()[:500]
        self._evidence.append(evidence)
        return {
            "schema": MANAGED_SESSION_SCHEMA,
            "observation": observed,
            "evidence": copy.deepcopy(evidence),
            "evidence_count": len(self._evidence),
        }

    def complete(
        self,
        *,
        lesson: Optional[str] = None,
        attribution: Optional[str] = None,
        outcome: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Close the task using accumulated host evidence.

        The expected outcome is derived deterministically.  Passing an explicit
        outcome is allowed only when it matches that evidence, preventing the
        host from claiming success after failed or incomplete verification.
        """
        self._require_active()
        if not self._evidence:
            raise ManagedSessionError("cannot complete a managed session without observable evidence")
        if lesson is not None and (not isinstance(lesson, str) or not lesson.strip()):
            raise ManagedSessionError("lesson must be a non-empty string when provided")
        if attribution is not None and (not isinstance(attribution, str) or not attribution.strip()):
            raise ManagedSessionError("attribution must be a non-empty string when provided")

        derived = self._derive_outcome()
        if outcome is not None:
            if outcome not in {"success", "partial", "failure"}:
                raise ManagedSessionError("outcome must be success, partial, or failure")
            if outcome != derived:
                raise ManagedSessionError(f"outcome conflicts with recorded evidence; expected {derived}")

        payload: Dict[str, Any] = {
            "task_id": self._task_id,
            "outcome": derived,
            "evidence": copy.deepcopy(self._evidence),
        }
        if lesson is not None:
            payload["lesson"] = lesson.strip()[:1000]
        if attribution is not None:
            payload["attribution"] = attribution.strip()
        try:
            result = self.runtime.finish(payload)
        except RuntimeValidationError:
            raise
        self._status = "closed"
        result["managed_session"] = {
            "schema": MANAGED_SESSION_SCHEMA,
            "status": self._status,
            "task_id": self._task_id,
            "derived_outcome": derived,
            "evidence_count": len(self._evidence),
        }
        return result

    def _derive_outcome(self) -> str:
        passed = [item for item in self._evidence if item["passed"]]
        failed = [item for item in self._evidence if not item["passed"]]
        passed_acceptance = {
            item.get("acceptance_id") for item in passed if isinstance(item.get("acceptance_id"), str)
        }
        all_required_passed = self._required_acceptance_ids <= passed_acceptance

        if all_required_passed and passed and not failed:
            return "success"
        if passed:
            return "partial"
        return "failure"

    def _observe(self, *, event_type: str, subject: str, summary: str, event: Mapping[str, Any]) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "event_type": event_type,
            "subject": subject.strip()[:500] or event_type,
            "actual": summary.strip()[:4000],
        }
        for field in _EVENT_METADATA:
            value = event.get(field)
            if isinstance(value, str) and value.strip():
                payload[field] = value.strip()
        return self.runtime.observe(str(self._task_id), payload)

    def _require_active(self) -> None:
        if self._status != "active" or not self._task_id:
            raise ManagedSessionError("managed session is not active; call start before recording or completing")
