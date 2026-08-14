"""Pure, persistent cognitive loop for Cordis Core.

The runtime deliberately owns state and cognition contracts only.  Model calls,
tool execution, workflow planning, and host integration remain external.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from .state_store import SqliteStateStore


COGNITIVE_IR_SCHEMA = "cordis.cognitive.v1"
STATE_SCHEMA = "cordis.state.v1"
VALID_STAKES = {"low", "medium", "high", "critical"}
VALID_OUTCOMES = {"success", "partial", "failure"}
VALID_ATTRIBUTIONS = {"world", "strategy", "capability", "evidence", "unknown"}

MAX_EPISODES = 500
MAX_FEEDBACK = 1_000
WORLD_PATTERN_MIN_EVIDENCE = 2


class CordisValidationError(ValueError):
    """Raised when a caller breaks the public Cordis contract."""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


def _text_list(value: Any, field: str, limit: int = 20) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise CordisValidationError(f"{field} must be a list")
    result: List[str] = []
    for item in value[:limit]:
        if not isinstance(item, str) or not item.strip():
            raise CordisValidationError(f"{field} entries must be non-empty strings")
        result.append(item.strip()[:1000])
    return result


def _acceptance_criteria(value: Any, limit: int = 20) -> List[Dict[str, Any]]:
    """Normalize explicit task acceptance criteria into a stable contract.

    Strings remain convenient for hosts, but the Cognitive IR always exposes
    IDs.  Feedback can therefore prove which declared condition an observation
    addresses instead of submitting an unbound outcome label.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        raise CordisValidationError("acceptance_evidence must be a list")
    criteria: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(value[:limit], start=1):
        if isinstance(item, str):
            criterion_id = f"criterion-{index}"
            description = item
            required = True
        elif isinstance(item, Mapping):
            criterion_id = item.get("id")
            description = item.get("description", item.get("summary"))
            required = item.get("required", True)
        else:
            raise CordisValidationError("acceptance_evidence entries must be strings or objects")
        if not isinstance(criterion_id, str) or not criterion_id.strip():
            raise CordisValidationError("acceptance_evidence.id must be a non-empty string")
        if not isinstance(description, str) or not description.strip():
            raise CordisValidationError("acceptance_evidence.description is required")
        if not isinstance(required, bool):
            raise CordisValidationError("acceptance_evidence.required must be boolean")
        criterion_id = criterion_id.strip()[:200]
        if criterion_id in seen:
            raise CordisValidationError("acceptance_evidence IDs must be unique")
        seen.add(criterion_id)
        criteria.append(
            {"id": criterion_id, "description": description.strip()[:1000], "required": required}
        )
    return criteria


def _evidence(value: Any, limit: int = 20) -> List[Dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise CordisValidationError("evidence must be a non-empty list")
    result: List[Dict[str, Any]] = []
    for item in value[:limit]:
        if not isinstance(item, Mapping):
            raise CordisValidationError("each evidence entry must be an object")
        kind = item.get("kind")
        summary = item.get("summary")
        passed = item.get("passed")
        if not isinstance(kind, str) or not kind.strip():
            raise CordisValidationError("evidence.kind is required")
        if not isinstance(summary, str) or not summary.strip():
            raise CordisValidationError("evidence.summary is required")
        if not isinstance(passed, bool):
            raise CordisValidationError("evidence.passed must be boolean")
        compact = {
            "id": item.get("id") if isinstance(item.get("id"), str) else f"ev-{uuid.uuid4().hex[:12]}",
            "kind": kind.strip()[:100],
            "summary": summary.strip()[:1000],
            "passed": passed,
        }
        if isinstance(item.get("uri"), str):
            compact["uri"] = item["uri"][:2000]
        if isinstance(item.get("acceptance_id"), str):
            compact["acceptance_id"] = item["acceptance_id"].strip()[:200]
        if isinstance(item.get("source_id"), str):
            compact["source_id"] = item["source_id"].strip()[:500]
        result.append(compact)
    return result


def _tokens(text: str) -> set[str]:
    """Small dependency-free relevance signal for compact episodic memory."""
    return set(re.findall(r"[a-z0-9_]{2,}|[\u4e00-\u9fff]{2}", text.lower()))


class JsonStateStore:
    """Atomic JSON persistence with no host- or provider-specific paths."""

    def __init__(self, path: Path):
        self.path = path

    def load(self, default: Mapping[str, Any]) -> Dict[str, Any]:
        if not self.path.exists():
            return copy.deepcopy(dict(default))
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                value = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            raise CordisValidationError(f"cannot load Cordis state: {exc}") from exc
        if not isinstance(value, dict) or value.get("schema") != STATE_SCHEMA:
            raise CordisValidationError("state file does not use cordis.state.v1")
        return value

    def save(self, state: Mapping[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(prefix=".cordis-", suffix=".json", dir=str(self.path.parent))
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(state, handle, ensure_ascii=False, sort_keys=True, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, self.path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)


class CordisRuntime:
    """Task preflight plus evidence-driven cross-task cognitive learning."""

    def __init__(self, state_path: os.PathLike[str] | str):
        self.store = SqliteStateStore(Path(state_path), key="core")
        self._lock = threading.RLock()
        self._state = self.store.load(self._initial_state())
        self._ensure_state_shape()

    @staticmethod
    def _initial_state() -> Dict[str, Any]:
        now = _now()
        return {
            "schema": STATE_SCHEMA,
            "created_at": now,
            "updated_at": now,
            "tasks": {},
            "feedback": [],
            "domains": {},
            "strategies": {},
            "episodes": [],
            "world_candidates": {},
            "world_patterns": [],
        }

    def _ensure_state_shape(self) -> None:
        for key, default in self._initial_state().items():
            if key not in {"schema", "created_at", "updated_at"}:
                self._state.setdefault(key, default)

    def _save(self) -> None:
        self._state["updated_at"] = _now()
        self.store.save(self._state)

    def initialize(self) -> None:
        """Explicitly materialize an empty durable state store."""
        with self._lock:
            self._save()

    def close(self) -> None:
        """Release the state-store connection; the runtime must not be reused."""
        store = getattr(self, "store", None)
        if store is not None and hasattr(store, "close"):
            store.close()

    @staticmethod
    def _task(payload: Mapping[str, Any]) -> Dict[str, Any]:
        value = payload.get("task", payload)
        if not isinstance(value, Mapping):
            raise CordisValidationError("task must be an object")
        goal = value.get("goal")
        domain = value.get("domain", "general")
        project_id = value.get("project_id", "global")
        strategy_id = value.get("strategy_id", "default")
        stakes = value.get("stakes", "medium")
        if not isinstance(goal, str) or not goal.strip():
            raise CordisValidationError("task.goal is required")
        for field, item in (("domain", domain), ("project_id", project_id), ("strategy_id", strategy_id)):
            if not isinstance(item, str) or not item.strip():
                raise CordisValidationError(f"task.{field} must be a non-empty string")
        if stakes not in VALID_STAKES:
            raise CordisValidationError("task.stakes must be low, medium, high, or critical")
        raw_authorization = value.get("authorization")
        authorization = {
            "status": "pending",
            "basis": "",
            "network_profile": "offline",
            "allowed_actions": [],
            "denied_actions": [],
        }
        if isinstance(raw_authorization, Mapping):
            status = raw_authorization.get("status", "pending")
            if status in {"pending", "granted", "denied"}:
                authorization["status"] = status
            basis = raw_authorization.get("basis")
            if isinstance(basis, str) and basis.strip():
                authorization["basis"] = basis.strip()[:1000]
            network_profile = raw_authorization.get("network_profile")
            if isinstance(network_profile, str) and network_profile.strip():
                authorization["network_profile"] = network_profile.strip()[:200]
            allowed = raw_authorization.get("allowed_actions")
            if isinstance(allowed, list):
                authorization["allowed_actions"] = [
                    str(item).strip()[:200] for item in allowed if isinstance(item, str) and item.strip()
                ][:100]
            denied = raw_authorization.get("denied_actions")
            if isinstance(denied, list):
                authorization["denied_actions"] = [
                    str(item).strip()[:200] for item in denied if isinstance(item, str) and item.strip()
                ][:100]
        return {
            "id": value.get("id") if isinstance(value.get("id"), str) else None,
            "goal": goal.strip()[:4000],
            "domain": domain.strip().lower()[:100],
            "project_id": project_id.strip()[:200],
            "strategy_id": strategy_id.strip()[:200],
            "stakes": stakes,
            "authorization": authorization,
        }

    @staticmethod
    def _domain_state(task: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "project_id": task["project_id"],
            "domain": task["domain"],
            "outcomes": 0,
            "calibration_error": 0.0,
            "review_pressure": 0.0,
            "world_uncertainty": 0.0,
            "capability_uncertainty": 0.0,
        }

    @staticmethod
    def _strategy_state(task: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "project_id": task["project_id"],
            "domain": task["domain"],
            "strategy_id": task["strategy_id"],
            "uses": 0,
            "successes": 0,
            "failures": 0,
            "partials": 0,
            "calibration_error": 0.0,
            "source": "default",
            "promotion_status": "active",
            "seed": None,
        }

    @staticmethod
    def _promotion_status(strategy: Mapping[str, Any]) -> str:
        """Deterministic seed -> active -> quarantined policy.

        A seed becomes active only after repeated, uncontradicted success; a
        strategy is quarantined after repeated failure.  Single-case success
        never promotes a seed, which keeps the strategy library resistant to
        overfitting.
        """
        uses = int(strategy.get("uses", 0))
        successes = int(strategy.get("successes", 0))
        failures = int(strategy.get("failures", 0))
        if failures >= 2:
            return "quarantined"
        if strategy.get("source") == "seed":
            if uses >= 3 and successes >= 2 and failures == 0:
                return "active"
            return "seed"
        return "active"

    def seed_strategy(
        self,
        *,
        strategy_id: str,
        domain: str = "general",
        project_id: str = "global",
        prefer: Iterable[str] = (),
        avoid: Iterable[str] = (),
        source_ref: str = "",
        evidence_ids: Iterable[str] = (),
        applicability: str = "",
    ) -> Dict[str, Any]:
        """Register a versioned, evidence-bound strategy seed.

        Seeds are reference strategies with provenance; they never act as
        proven policy until repeated evidence promotes them.  CORDIS enforces
        the promotion gate, so a single success cannot inflate a seed.
        """
        if not isinstance(strategy_id, str) or not strategy_id.strip():
            raise CordisValidationError("strategy_id must be a non-empty string")
        if not isinstance(domain, str) or not domain.strip():
            raise CordisValidationError("domain must be a non-empty string")
        if not isinstance(project_id, str) or not project_id.strip():
            raise CordisValidationError("project_id must be a non-empty string")
        prefer_list = [str(item).strip()[:200] for item in prefer if isinstance(item, str) and item.strip()]
        avoid_list = [str(item).strip()[:200] for item in avoid if isinstance(item, str) and item.strip()]
        evidence_list = [str(item).strip()[:500] for item in evidence_ids if isinstance(item, str) and item.strip()]
        with self._lock:
            key = f"{project_id}:{domain}:{strategy_id}"
            strategy = self._state["strategies"].setdefault(
                key,
                self._strategy_state(
                    {"project_id": project_id, "domain": domain, "strategy_id": strategy_id}
                ),
            )
            strategy.update(
                {
                    "source": "seed",
                    "promotion_status": "seed",
                    "prefer": prefer_list,
                    "avoid": avoid_list,
                    "seed": {
                        "source_ref": str(source_ref or "").strip()[:1000],
                        "evidence_ids": evidence_list,
                        "applicability": str(applicability or "").strip()[:1000],
                    },
                }
            )
            self._save()
            return copy.deepcopy(strategy)

    @staticmethod
    def _domain_key(task: Mapping[str, Any]) -> str:
        return f"{task['project_id']}:{task['domain']}"

    @staticmethod
    def _strategy_key(task: Mapping[str, Any]) -> str:
        return f"{task['project_id']}:{task['domain']}:{task['strategy_id']}"

    def _episodes_for(self, task: Mapping[str, Any], limit: int = 3) -> List[Dict[str, Any]]:
        target_tokens = _tokens(task["goal"])
        matches = []
        for episode in self._state["episodes"]:
            if episode["domain"] != task["domain"]:
                continue
            if episode["project_id"] not in {task["project_id"], "global"}:
                continue
            episode_tokens = _tokens(f"{episode['goal']} {episode.get('lesson') or ''}")
            relevance = len(target_tokens & episode_tokens) / max(len(target_tokens), 1)
            if relevance or episode["project_id"] == task["project_id"]:
                matches.append((relevance + (0.05 if episode["project_id"] == task["project_id"] else 0), episode))
        matches.sort(key=lambda item: (item[0], item[1]["at"]), reverse=True)
        return [
            {key: episode.get(key) for key in ("id", "outcome", "attribution", "lesson", "evidence_count")}
            for _, episode in matches[:limit]
        ]

    def _world_for(self, task: Mapping[str, Any], limit: int = 3) -> List[Dict[str, Any]]:
        target_tokens = _tokens(task["goal"])
        matches = []
        for pattern in self._state["world_patterns"]:
            if pattern["domain"] != task["domain"]:
                continue
            if pattern.get("project_id") != task["project_id"]:
                continue
            relevance = len(target_tokens & _tokens(pattern["statement"]))
            matches.append((relevance, pattern))
        matches.sort(key=lambda item: (item[0], item[1]["evidence_count"]), reverse=True)
        return [
            {key: pattern[key] for key in ("id", "statement", "confidence", "evidence_count")}
            for _, pattern in matches[:limit]
        ]

    def _strategy_entropy(self, task: Mapping[str, Any]) -> Optional[float]:
        counts = [
            int(state["uses"])
            for state in self._state["strategies"].values()
            if state.get("project_id") == task["project_id"]
            and state.get("domain") == task["domain"]
            and int(state["uses"]) > 0
        ]
        total = sum(counts)
        if total < 2:
            return None
        if len(counts) == 1:
            return 0.0
        entropy = -sum((count / total) * math.log2(count / total) for count in counts)
        return round(entropy / math.log2(len(counts)), 3)

    @staticmethod
    def _risk(complexity: float, stakes: str, unknowns: int, domain: Mapping[str, Any]) -> float:
        stake_weight = {"low": 0.15, "medium": 0.4, "high": 0.7, "critical": 1.0}[stakes]
        return _clamp(
            0.35 * complexity
            + 0.25 * stake_weight
            + 0.20 * min(1.0, unknowns / 6)
            + 0.08 * float(domain["calibration_error"])
            + 0.06 * float(domain["review_pressure"])
            + 0.03 * float(domain["world_uncertainty"])
            + 0.03 * float(domain["capability_uncertainty"])
        )

    def preflight(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Build a Cognitive IR from current, evidence-backed Cordis state."""
        if not isinstance(payload, Mapping):
            raise CordisValidationError("request body must be an object")
        task = self._task(payload)
        unknowns = _text_list(payload.get("unknowns"), "unknowns")
        acceptance = _acceptance_criteria(payload.get("acceptance_evidence"))
        complexity = payload.get("complexity", 0.5)
        if not isinstance(complexity, (int, float)):
            raise CordisValidationError("complexity must be a number between 0 and 1")
        complexity = _clamp(float(complexity))

        with self._lock:
            domain = self._state["domains"].setdefault(self._domain_key(task), self._domain_state(task))
            strategy_key = self._strategy_key(task)
            strategy = self._state["strategies"].setdefault(strategy_key, self._strategy_state(task))
            uses = int(strategy["uses"])
            successes = int(strategy["successes"])
            failures = int(strategy["failures"])
            expected_success = (successes + 1) / (uses + 2)
            expected_success = _clamp(expected_success - float(strategy["calibration_error"]) * 0.35)
            expected_success = _clamp(expected_success - float(domain["calibration_error"]) * 0.5)
            entropy = self._strategy_entropy(task)
            risk = self._risk(complexity, task["stakes"], len(unknowns), domain)
            repeat_failed = failures > successes and failures > 0
            exploration_required = entropy is not None and entropy < 0.35 and uses >= 2
            advisor_required = (
                task["stakes"] == "critical"
                or risk >= 0.62
                or float(domain["review_pressure"]) >= 0.45
                or repeat_failed
            )
            authorization = task.get("authorization") or {}
            authorization_required = authorization.get("status", "pending") != "granted" and (
                task["stakes"] in {"high", "critical"} or risk >= 0.45
            )
            if authorization_required:
                advisor_required = True
            avoid = ["blind_retry", "claim_without_evidence"]
            prefer = ["read_before_write", "smallest_reversible_change", "prove_with_observable_evidence"]
            if authorization_required:
                avoid.append("act_without_authorization")
                prefer.append("request_authorization_before_act")
            if repeat_failed:
                avoid.append(f"repeat_failed_strategy:{task['strategy_id']}")
                prefer.append("compare_alternative_strategy")
            if exploration_required:
                prefer.append("seek_strategy_diversity")

            task_id = task["id"] or f"cordis-{uuid.uuid4().hex[:12]}"
            existing = self._state["tasks"].get(task_id)
            if existing:
                raise CordisValidationError("task.id already exists; task IDs are immutable and single-use")
            ir = {
                "schema": COGNITIVE_IR_SCHEMA,
                "task": {**task, "id": task_id},
                "state": {
                    "relevant_memory": self._episodes_for(task),
                    "relevant_world_patterns": self._world_for(task),
                    "capability_uncertainty": round(float(domain["capability_uncertainty"]), 3),
                },
                "prediction": {
                    "expected_success_probability": round(expected_success, 3),
                    "risk_score": round(risk, 3),
                    "strategy_entropy": entropy,
                    "strategy_evidence": {
                        "uses": uses,
                        "successes": successes,
                        "failures": failures,
                        "partials": int(strategy["partials"]),
                        "calibration_error": round(float(strategy["calibration_error"]), 3),
                    },
                },
                "strategy": {
                    "id": task["strategy_id"],
                    "status": "avoid_until_revalidated" if repeat_failed else "available",
                    "source": strategy.get("source", "default"),
                    "promotion_status": strategy.get("promotion_status", "active"),
                    "prefer": prefer,
                    "avoid": avoid,
                    "exploration_required": exploration_required,
                },
                "verification": {"acceptance_evidence": acceptance, "unknowns": unknowns},
                "escalation": {
                    "advisor_required": advisor_required,
                    "authorization_required": authorization_required,
                    "authorization": authorization,
                },
            }
            self._state["tasks"][task_id] = {
                "created_at": _now(),
                "task": ir["task"],
                "prediction": ir["prediction"],
                "cognitive_ir": ir,
                "feedback": [],
                "status": "open",
            }
            self._trim_tasks()
            self._save()
            return copy.deepcopy(ir)

    @staticmethod
    def _ema(before: float, sample: float, rate: float) -> float:
        return _clamp(before * (1.0 - rate) + sample * rate)

    @staticmethod
    def attribute(
        outcome: str, evidence: Iterable[Mapping[str, Any]], hint: Optional[str] = None
    ) -> Dict[str, str]:
        """Return an evidence-backed attribution without a model dependency.

        Workflows can submit a reviewed ``hint`` when they have stronger
        domain knowledge.  Without one, Cordis uses transparent evidence-kind
        rules and returns ``unknown`` instead of inventing a causal claim.
        """
        if hint is not None:
            if hint not in VALID_ATTRIBUTIONS:
                raise CordisValidationError("attribution must name a supported Cordis attribution")
            if outcome == "success" and hint != "unknown":
                raise CordisValidationError("successful feedback cannot attribute a failure axis")
            evidence_axis = CordisRuntime._evidence_axis(outcome, evidence)
            if evidence_axis["axis"] not in {"unknown", hint}:
                raise CordisValidationError("attribution conflicts with evidence kind")
            return {"axis": hint, "source": "workflow_hint"}
        return CordisRuntime._evidence_axis(outcome, evidence)

    @staticmethod
    def _evidence_axis(outcome: str, evidence: Iterable[Mapping[str, Any]]) -> Dict[str, str]:
        if outcome == "success":
            return {"axis": "unknown", "source": "no_failure_to_attribute"}
        kinds = {str(item.get("kind", "")).lower() for item in evidence}
        if kinds & {"network", "provider", "environment", "external"}:
            return {"axis": "world", "source": "evidence_kind"}
        if kinds & {"model", "tool", "executor", "capability"}:
            return {"axis": "capability", "source": "evidence_kind"}
        if kinds & {"plan", "strategy", "approach"}:
            return {"axis": "strategy", "source": "evidence_kind"}
        if kinds & {"validation", "evidence"}:
            return {"axis": "evidence", "source": "evidence_kind"}
        return {"axis": "unknown", "source": "insufficient_evidence"}

    @staticmethod
    def _validate_feedback_contract(
        outcome: str, score: float, evidence: List[Mapping[str, Any]], acceptance: List[Mapping[str, Any]]
    ) -> None:
        """Reject feedback that cannot support a trustworthy state transition."""
        passed = sum(1 for item in evidence if item["passed"])
        failed = len(evidence) - passed
        if outcome == "success" and failed:
            raise CordisValidationError("success feedback cannot include failed evidence")
        if outcome == "failure" and not failed:
            raise CordisValidationError("failure feedback requires failed evidence")
        expected_score = {"success": 1.0, "partial": 0.5, "failure": 0.0}[outcome]
        if abs(score - expected_score) > 1e-9:
            raise CordisValidationError("outcome_score must match the declared outcome")

        criteria = {criterion["id"]: criterion for criterion in acceptance}
        supplied_ids = {item.get("acceptance_id") for item in evidence if item.get("acceptance_id")}
        unknown_ids = supplied_ids - set(criteria)
        if unknown_ids:
            raise CordisValidationError("evidence references an unknown acceptance criterion")
        if outcome == "success" and any(item["required"] for item in criteria.values()):
            required_ids = {item["id"] for item in criteria.values() if item["required"]}
            passed_ids = {item.get("acceptance_id") for item in evidence if item["passed"]}
            if not required_ids <= passed_ids:
                raise CordisValidationError("success feedback must prove every required acceptance criterion")
        if outcome == "partial":
            required_ids = {item["id"] for item in criteria.values() if item["required"]}
            passed_ids = {item.get("acceptance_id") for item in evidence if item["passed"]}
            incomplete_acceptance = bool(required_ids - passed_ids)
            if not (passed and failed) and not incomplete_acceptance:
                raise CordisValidationError(
                    "partial feedback requires mixed evidence or incomplete required acceptance criteria"
                )

    def feedback(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Record evidence, calculate difference, attribute it, and update state."""
        if not isinstance(payload, Mapping):
            raise CordisValidationError("request body must be an object")
        task_id = payload.get("task_id")
        outcome = payload.get("outcome")
        attribution_hint = payload.get("attribution")
        if not isinstance(task_id, str) or not task_id:
            raise CordisValidationError("task_id is required")
        if outcome not in VALID_OUTCOMES:
            raise CordisValidationError("outcome must be success, partial, or failure")
        evidence = _evidence(payload.get("evidence"))
        attribution = self.attribute(outcome, evidence, attribution_hint)
        lesson = payload.get("lesson")
        if lesson is not None and (not isinstance(lesson, str) or not lesson.strip()):
            raise CordisValidationError("lesson must be a non-empty string when provided")
        score = payload.get("outcome_score", {"success": 1.0, "partial": 0.5, "failure": 0.0}[outcome])
        if not isinstance(score, (int, float)):
            raise CordisValidationError("outcome_score must be a number between 0 and 1")
        score = _clamp(float(score))

        with self._lock:
            record = self._state["tasks"].get(task_id)
            if not record:
                raise CordisValidationError("unknown task_id; call preflight before feedback")
            if record.get("status", "open") != "open":
                raise CordisValidationError("task feedback is already finalized")
            acceptance = record["cognitive_ir"]["verification"]["acceptance_evidence"]
            self._validate_feedback_contract(outcome, score, evidence, acceptance)
            task = record["task"]
            domain = self._state["domains"].setdefault(self._domain_key(task), self._domain_state(task))
            strategy = self._state["strategies"].setdefault(
                self._strategy_key(task), self._strategy_state(task)
            )
            predicted = float(record["prediction"]["expected_success_probability"])
            difference = abs(predicted - score)
            rate = 0.20
            domain["outcomes"] += 1
            domain["calibration_error"] = self._ema(float(domain["calibration_error"]), difference, rate)
            strategy["uses"] += 1
            if outcome == "success":
                strategy["successes"] += 1
            elif outcome == "failure":
                strategy["failures"] += 1
            else:
                strategy["partials"] += 1
            strategy["calibration_error"] = self._ema(float(strategy["calibration_error"]), difference, rate)
            strategy["promotion_status"] = self._promotion_status(strategy)
            updates = ["calibration_error", "strategy_outcome"]
            if attribution["axis"] == "strategy":
                domain["review_pressure"] = self._ema(float(domain["review_pressure"]), difference, rate)
                updates.append("review_pressure")
            elif attribution["axis"] == "capability":
                domain["capability_uncertainty"] = self._ema(
                    float(domain["capability_uncertainty"]), difference, rate
                )
                updates.append("capability_uncertainty")
            elif attribution["axis"] == "world":
                domain["world_uncertainty"] = self._ema(float(domain["world_uncertainty"]), difference, rate)
                updates.append("world_uncertainty")

            event = {
                "id": f"fb-{uuid.uuid4().hex[:12]}",
                "at": _now(),
                "task_id": task_id,
                "outcome": outcome,
                "outcome_score": round(score, 3),
                "expected_success_probability": round(predicted, 3),
                "difference": round(difference, 3),
                "attribution": attribution["axis"],
                "attribution_source": attribution["source"],
                "evidence": evidence,
                "lesson": lesson.strip()[:1000] if lesson else None,
            }
            record["feedback"].append(event)
            record["status"] = "finalized"
            record["finalized_at"] = event["at"]
            self._state["feedback"].append(event)
            self._state["feedback"] = self._state["feedback"][-MAX_FEEDBACK:]
            self._add_episode(task, event)
            if attribution["axis"] == "world" and lesson:
                self._observe_world_pattern(task["project_id"], task["domain"], lesson, evidence, task_id)
                updates.append("world_pattern_candidate")
            self._save()
            return {
                "schema": "cordis.feedback-result.v1",
                "event": copy.deepcopy(event),
                "state_updates": updates,
                "next_preflight_effect": {
                    "strategy_entropy": self._strategy_entropy(task),
                    "review_pressure": round(float(domain["review_pressure"]), 3),
                    "world_uncertainty": round(float(domain["world_uncertainty"]), 3),
                    "capability_uncertainty": round(float(domain["capability_uncertainty"]), 3),
                },
            }

    def _add_episode(self, task: Mapping[str, Any], event: Mapping[str, Any]) -> None:
        self._state["episodes"].append(
            {
                "id": f"ep-{uuid.uuid4().hex[:12]}",
                "at": event["at"],
                "goal": task["goal"],
                "domain": task["domain"],
                "project_id": task["project_id"],
                "strategy_id": task["strategy_id"],
                "outcome": event["outcome"],
                "attribution": event["attribution"],
                "lesson": event.get("lesson"),
                "evidence_count": len(event["evidence"]),
            }
        )
        self._state["episodes"] = self._state["episodes"][-MAX_EPISODES:]

    def _observe_world_pattern(
        self,
        project_id: str,
        domain: str,
        statement: str,
        evidence: Iterable[Mapping[str, Any]],
        task_id: str,
    ) -> None:
        key = f"{project_id}:{domain}:{statement.strip().lower()[:500]}"
        candidate = self._state["world_candidates"].setdefault(
            key,
            {
                "id": f"wc-{uuid.uuid4().hex[:12]}",
                "project_id": project_id,
                "domain": domain,
                "statement": statement.strip()[:500],
                "evidence_count": 0,
                "task_ids": [],
                "source_ids": [],
            },
        )
        candidate.setdefault("task_ids", [])
        candidate.setdefault("source_ids", [])
        source_ids = {str(item.get("source_id") or f"task:{task_id}") for item in evidence}
        new_sources = source_ids - set(candidate["source_ids"])
        candidate["source_ids"].extend(sorted(new_sources))
        if task_id not in candidate["task_ids"]:
            candidate["task_ids"].append(task_id)
        candidate["evidence_count"] = len(candidate["source_ids"])
        if candidate["evidence_count"] < WORLD_PATTERN_MIN_EVIDENCE:
            return
        for pattern in self._state["world_patterns"]:
            if (
                pattern["statement"].lower() == candidate["statement"].lower()
                and pattern["domain"] == domain
                and pattern.get("project_id") == project_id
            ):
                pattern["evidence_count"] = candidate["evidence_count"]
                pattern["confidence"] = round(_clamp(0.5 + candidate["evidence_count"] * 0.1), 3)
                return
        self._state["world_patterns"].append(
            {
                "id": f"wp-{uuid.uuid4().hex[:12]}",
                "project_id": project_id,
                "domain": domain,
                "statement": candidate["statement"],
                "evidence_count": candidate["evidence_count"],
                "confidence": round(_clamp(0.5 + candidate["evidence_count"] * 0.1), 3),
            }
        )

    def status(self) -> Dict[str, Any]:
        with self._lock:
            strategies = {
                key: {
                    "uses": state["uses"],
                    "successes": state["successes"],
                    "failures": state["failures"],
                    "partials": state["partials"],
                    "calibration_error": round(float(state["calibration_error"]), 3),
                    "source": state.get("source", "default"),
                    "promotion_status": state.get("promotion_status", "active"),
                }
                for key, state in self._state["strategies"].items()
            }
            recent_failures = [
                {
                    "id": event["id"],
                    "task_id": event["task_id"],
                    "at": event["at"],
                    "attribution": event["attribution"],
                    "difference": event["difference"],
                    "lesson": event["lesson"],
                }
                for event in reversed(self._state["feedback"])
                if event["outcome"] == "failure"
            ][:10]
            return {
                "schema": STATE_SCHEMA,
                "updated_at": self._state["updated_at"],
                "task_count": len(self._state["tasks"]),
                "feedback_count": len(self._state["feedback"]),
                "episode_count": len(self._state["episodes"]),
                "world_pattern_count": len(self._state["world_patterns"]),
                "domains": copy.deepcopy(self._state["domains"]),
                "strategies": strategies,
                "recent_failures": recent_failures,
            }

    def _trim_tasks(self) -> None:
        if len(self._state["tasks"]) <= 500:
            return
        oldest = sorted(self._state["tasks"].items(), key=lambda item: item[1]["created_at"])[: -500]
        for task_id, _ in oldest:
            del self._state["tasks"][task_id]
