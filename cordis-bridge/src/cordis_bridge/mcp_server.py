"""Optional FastMCP transport; importing this module does not require MCP."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Mapping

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

    @server.tool(name="cordis_begin", description="Start a structured CORDIS task and receive compact cognitive context.")
    def cordis_begin(payload: dict[str, Any]) -> dict[str, Any]:
        return service.begin(payload)

    @server.tool(name="cordis_query", description="Retrieve novel project-safe cognition for an active CORDIS task.")
    def cordis_query(payload: dict[str, Any]) -> dict[str, Any]:
        return service.query(payload)

    @server.tool(name="cordis_observe", description="Record a plan, tool, test, artifact, or error event for an active task.")
    def cordis_observe(payload: dict[str, Any]) -> dict[str, Any]:
        return service.observe(payload)

    @server.tool(name="cordis_check_action", description="Return a deterministic attention-drift and destructive-action signal.")
    def cordis_check_action(payload: dict[str, Any]) -> dict[str, Any]:
        return service.check_action(payload)

    @server.tool(name="cordis_finish", description="Finalize a task with outcome, evidence, attribution, and optional lesson.")
    def cordis_finish(payload: dict[str, Any]) -> dict[str, Any]:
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
