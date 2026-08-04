"""Optional FastMCP transport; importing this module does not require MCP."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from .service import CordisService


class McpUnavailableError(RuntimeError):
    """Raised only when the optional ``mcp`` dependency is absent."""


def create_server(data_dir: str | Path | None = None) -> Any:
    """Build a stdio MCP server around one persistent Bridge service."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as error:
        raise McpUnavailableError("MCP support requires: pip install 'cordis-bridge[mcp]'") from error

    service = CordisService(data_dir)
    server = FastMCP(
        "CORDIS",
        instructions=(
            "CORDIS is a model-agnostic cognitive runtime. Call cordis_begin before work, "
            "record meaningful events, then call cordis_finish with observable evidence."
        ),
    )

    @server.tool(
        name="cordis_begin",
        description="Start one task. Extract goal and metadata from the user's current request; do not wrap arguments.",
    )
    def cordis_begin(
        goal: str,
        project_id: str = "global",
        domain: str = "general",
        strategy_id: str = "default",
        stakes: str = "medium",
        complexity: float = 0.5,
        task_id: str | None = None,
        current_step: str | None = None,
        constraints: list[str] | None = None,
        acceptance_evidence: list[str | dict[str, Any]] | None = None,
        unknowns: list[str] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "task": {
                "goal": goal,
                "project_id": project_id,
                "domain": domain,
                "strategy_id": strategy_id,
                "stakes": stakes,
            },
            "complexity": complexity,
        }
        if task_id is not None:
            payload["task"]["id"] = task_id
        if current_step is not None:
            payload["current_step"] = current_step
        if constraints is not None:
            payload["constraints"] = constraints
        if acceptance_evidence is not None:
            payload["acceptance_evidence"] = acceptance_evidence
        if unknowns is not None:
            payload["unknowns"] = unknowns
        return service.begin(payload)

    @server.tool(name="cordis_query", description="Retrieve novel project-safe cognition for an active CORDIS task.")
    def cordis_query(
        task_id: str,
        intent: str,
        scopes: list[str] | None = None,
        kinds: list[str] | None = None,
        limit: int = 3,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"task_id": task_id, "intent": intent, "limit": limit}
        if scopes is not None:
            payload["scopes"] = scopes
        if kinds is not None:
            payload["kinds"] = kinds
        return service.query(payload)

    @server.tool(name="cordis_observe", description="Record a plan, tool, test, artifact, or error event for an active task.")
    def cordis_observe(
        task_id: str,
        event_type: str,
        subject: str | None = None,
        actual: str | None = None,
        summary: str | None = None,
        expected: str | None = None,
        tool: str | None = None,
        error_class: str | None = None,
        event_id: str | None = None,
        scope: str | None = None,
        conversation_id: str | None = None,
        plan_id: str | None = None,
        step_id: str | None = None,
        model: str | None = None,
        environment: str | None = None,
        uri: str | None = None,
    ) -> dict[str, Any]:
        event: dict[str, Any] = {"event_type": event_type}
        optional = {
            "subject": subject,
            "actual": actual,
            "summary": summary,
            "expected": expected,
            "tool": tool,
            "error_class": error_class,
            "id": event_id,
            "scope": scope,
            "conversation_id": conversation_id,
            "plan_id": plan_id,
            "step_id": step_id,
            "model": model,
            "environment": environment,
            "uri": uri,
        }
        event.update({key: value for key, value in optional.items() if value is not None})
        return service.observe({"task_id": task_id, "event": event})

    @server.tool(name="cordis_check_action", description="Return a deterministic attention-drift and destructive-action signal.")
    def cordis_check_action(task_id: str, description: str, purpose: str) -> dict[str, Any]:
        return service.check_action(
            {"task_id": task_id, "action": {"description": description, "purpose": purpose}}
        )

    @server.tool(name="cordis_finish", description="Finalize a task with outcome, evidence, attribution, and optional lesson.")
    def cordis_finish(
        task_id: str,
        outcome: str,
        evidence: list[dict[str, Any]],
        attribution: str | None = None,
        lesson: str | None = None,
        outcome_score: float | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"task_id": task_id, "outcome": outcome, "evidence": evidence}
        if attribution is not None:
            payload["attribution"] = attribution
        if lesson is not None:
            payload["lesson"] = lesson
        if outcome_score is not None:
            payload["outcome_score"] = outcome_score
        return service.finish(payload)

    @server.tool(name="cordis_status", description="Return observable Core, Memory, and active-task state.")
    def cordis_status() -> dict[str, Any]:
        return service.status()

    @server.tool(
        name="cordis_workflow_begin",
        description="Create a durable task contract and deterministic workflow control state. This does not call a model or execute tools.",
    )
    def cordis_workflow_begin(
        task_id: str,
        goal: str,
        project_id: str = "global",
        domain: str = "general",
        stakes: str = "medium",
        complexity: float = 0.5,
        irreversibility: float = 0.0,
        novelty: float = 0.5,
        constraints: list[str] | None = None,
        acceptance_evidence: list[str | dict[str, Any]] | None = None,
        scope_in: list[str] | None = None,
        scope_out: list[str] | None = None,
        known_facts: list[dict[str, Any]] | None = None,
        unknowns: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        return service.workflow_begin(
            {
                "task_id": task_id,
                "task": {
                    "goal": goal,
                    "project_id": project_id,
                    "domain": domain,
                    "stakes": stakes,
                },
                "complexity": complexity,
                "irreversibility": irreversibility,
                "novelty": novelty,
                "constraints": constraints or [],
                "acceptance_evidence": acceptance_evidence,
                "scope": {"in": scope_in or [], "out": scope_out or []},
                "known_facts": known_facts or [],
                "unknowns": unknowns or [],
            }
        )

    @server.tool(
        name="cordis_workflow_submit_plan",
        description="Validate and attach a provider-neutral cordis.plan.v1 document proposed by a host or planner.",
    )
    def cordis_workflow_submit_plan(workflow_id: str, plan: dict[str, Any]) -> dict[str, Any]:
        return service.workflow_submit_plan({"workflow_id": workflow_id, "plan": plan})

    @server.tool(
        name="cordis_workflow_submit_step_result",
        description="Validate a cordis.step-result.v1 document and advance or gate the active workflow step.",
    )
    def cordis_workflow_submit_step_result(
        workflow_id: str, step_result: dict[str, Any]
    ) -> dict[str, Any]:
        return service.workflow_submit_step_result(
            {"workflow_id": workflow_id, "step_result": step_result}
        )

    @server.tool(
        name="cordis_workflow_approve_step",
        description="Record explicit host approval before the current approval-gated workflow step may accept a result.",
    )
    def cordis_workflow_approve_step(
        workflow_id: str, step_id: str, approved_by: str, reason: str | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "workflow_id": workflow_id,
            "step_id": step_id,
            "approved_by": approved_by,
        }
        if reason is not None:
            payload["reason"] = reason
        return service.workflow_approve_step(payload)

    @server.tool(
        name="cordis_workflow_replan",
        description="Replace a plan only after the active workflow explicitly entered awaiting_replan.",
    )
    def cordis_workflow_replan(workflow_id: str, plan: dict[str, Any]) -> dict[str, Any]:
        return service.workflow_replan({"workflow_id": workflow_id, "plan": plan})

    @server.tool(
        name="cordis_workflow_finish",
        description="Close a terminal workflow and feed its accumulated evidence through CORDIS Core learning.",
    )
    def cordis_workflow_finish(
        workflow_id: str,
        outcome: str | None = None,
        lesson: str | None = None,
        attribution: str | None = None,
    ) -> dict[str, Any]:
        feedback = {
            key: value
            for key, value in {
                "outcome": outcome,
                "lesson": lesson,
                "attribution": attribution,
            }.items()
            if value is not None
        }
        return service.workflow_finish({"workflow_id": workflow_id, "feedback": feedback})

    @server.tool(
        name="cordis_workflow_get",
        description="Return the current durable workflow state and active step without calling a model.",
    )
    def cordis_workflow_get(workflow_id: str) -> dict[str, Any]:
        return service.workflow_get({"workflow_id": workflow_id})

    # Keep ownership explicit for embedding hosts and Bridge tests. FastMCP
    # itself does not manage application resources constructed outside a
    # lifespan callback.
    setattr(server, "cordis_service", service)
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cordis-mcp", description="Run CORDIS as a stdio MCP server")
    parser.add_argument("--data-dir", default=".cordis", help="directory containing CORDIS durable state")
    args = parser.parse_args(argv)
    try:
        server = create_server(args.data_dir)
    except McpUnavailableError as error:
        parser.error(str(error))
    try:
        server.run(transport="stdio")
    finally:
        server.cordis_service.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
