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
