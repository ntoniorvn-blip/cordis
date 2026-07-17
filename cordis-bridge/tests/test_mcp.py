from __future__ import annotations

import importlib.util
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

if importlib.util.find_spec("mcp"):
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
else:  # Keep the source suite usable without the optional transport dependency.
    ClientSession = StdioServerParameters = stdio_client = None

from cordis_bridge.mcp_server import create_server


@unittest.skipUnless(importlib.util.find_spec("mcp"), "optional mcp package is not installed")
class CordisMcpTests(unittest.TestCase):
    def test_server_registers_the_six_bridge_tools(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            server = create_server(directory)
            try:
                names = {tool.name for tool in asyncio.run(server.list_tools())}
            finally:
                server.cordis_service.close()
        self.assertEqual(
            names,
            {
                "cordis_begin",
                "cordis_query",
                "cordis_observe",
                "cordis_check_action",
                "cordis_finish",
                "cordis_status",
            },
        )


@unittest.skipUnless(importlib.util.find_spec("mcp"), "optional mcp package is not installed")
class CordisMcpStdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_server_handles_a_real_begin_request(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "cordis_bridge.mcp_server", "--data-dir", str(Path(directory) / "state")],
            )
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    self.assertIn("cordis_begin", {tool.name for tool in listed.tools})
                    result = await session.call_tool(
                        "cordis_begin",
                        {
                            "payload": {
                                "task": {
                                    "goal": "Verify the MCP transport",
                                    "domain": "software",
                                    "project_id": "mcp-test",
                                    "strategy_id": "inspect",
                                    "stakes": "low",
                                },
                                "complexity": 0.1,
                                "acceptance_evidence": ["MCP response is returned"],
                            }
                        },
                    )
        self.assertFalse(result.isError)
        self.assertIn("cordis.runtime.v1", result.content[0].text)
