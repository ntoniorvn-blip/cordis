from __future__ import annotations

import importlib.util
import asyncio
import json
import os
import sqlite3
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
    def test_server_registers_bridge_and_workflow_tools(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            server = create_server(directory)
            try:
                names = {tool.name for tool in asyncio.run(server.list_tools())}
            finally:
                server.cordis_service.close()
        self.assertTrue(
            {
                "cordis_begin",
                "cordis_query",
                "cordis_observe",
                "cordis_check_action",
                "cordis_finish",
                "cordis_status",
            }.issubset(names)
        )
        self.assertTrue(
            {
                "cordis_workflow_begin",
                "cordis_workflow_submit_plan",
                "cordis_workflow_submit_step_result",
                "cordis_workflow_approve_step",
                "cordis_workflow_replan",
                "cordis_workflow_finish",
                "cordis_workflow_get",
            }.issubset(names)
        )

    def test_server_exposes_required_task_fields_without_payload_wrappers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            server = create_server(directory)
            try:
                tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
            finally:
                server.cordis_service.close()
        begin = tools["cordis_begin"].inputSchema
        self.assertEqual(
            set(begin["required"]),
            {"goal"},
        )
        self.assertNotIn("payload", begin["properties"])
        self.assertEqual(
            set(tools["cordis_check_action"].inputSchema["required"]),
            {"task_id", "description", "purpose"},
        )
        self.assertEqual(
            set(tools["cordis_observe"].inputSchema["required"]),
            {"task_id", "event_type"},
        )
        self.assertIn("conversation_id", tools["cordis_observe"].inputSchema["properties"])
        self.assertIn("plan_id", tools["cordis_observe"].inputSchema["properties"])
        workflow_begin = tools["cordis_workflow_begin"].inputSchema
        self.assertEqual(set(workflow_begin["required"]), {"task_id", "goal"})
        self.assertNotIn("payload", workflow_begin["properties"])
        self.assertEqual(
            set(tools["cordis_workflow_submit_plan"].inputSchema["required"]),
            {"workflow_id", "plan"},
        )

@unittest.skipUnless(importlib.util.find_spec("mcp"), "optional mcp package is not installed")
class CordisMcpStdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_server_handles_a_real_complete_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "cordis_bridge.mcp_server", "--data-dir", str(Path(directory) / "state")],
                env=dict(os.environ),
            )
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    self.assertIn("cordis_begin", {tool.name for tool in listed.tools})
                    result = await session.call_tool(
                        "cordis_begin",
                        {
                            "goal": "Verify the MCP transport",
                            "domain": "software",
                            "project_id": "mcp-test",
                            "strategy_id": "inspect",
                            "stakes": "low",
                            "complexity": 0.1,
                            "task_id": "mcp-explicit-task",
                            "acceptance_evidence": [
                                {"id": "schema", "description": "MCP lifecycle completes", "required": True}
                            ],
                        },
                    )
                    self.assertFalse(result.isError)
                    task_id = json.loads(result.content[0].text)["result"]["task_id"]
                    self.assertEqual(task_id, "mcp-explicit-task")
                    observed = await session.call_tool(
                        "cordis_observe",
                        {
                            "task_id": task_id,
                            "event_type": "test_passed",
                            "summary": "begin and observe returned structured results",
                            "expected": "MCP lifecycle completes",
                            "tool": "unittest",
                            "event_id": "mcp-event-explicit",
                            "scope": "project",
                            "conversation_id": "conversation-1",
                            "plan_id": "plan-1",
                            "step_id": "step-1",
                            "model": "test-model",
                            "environment": "test-environment",
                            "error_class": "none",
                            "uri": "test://mcp-lifecycle",
                        },
                    )
                    self.assertFalse(observed.isError)
                    checked = await session.call_tool(
                        "cordis_check_action",
                        {
                            "task_id": task_id,
                            "description": "Finish MCP transport verification",
                            "purpose": "Verify the MCP transport lifecycle",
                        },
                    )
                    self.assertFalse(checked.isError)
                    finished = await session.call_tool(
                        "cordis_finish",
                        {
                            "task_id": task_id,
                            "outcome": "success",
                            "evidence": [
                                {
                                    "kind": "test",
                                    "passed": True,
                                    "summary": "real stdio lifecycle passed",
                                    "acceptance_id": "schema",
                                }
                            ],
                            "lesson": "Flat MCP contracts prevent wrapper-shape ambiguity.",
                        },
                    )
            connection = sqlite3.connect(Path(directory) / "state" / "cognition.db")
            try:
                row = connection.execute(
                    "SELECT scope, conversation_id, subject, content, metadata_json "
                    "FROM memory_items WHERE id = ?",
                    ("mcp-event-explicit",),
                ).fetchone()
            finally:
                connection.close()
            self.assertIsNotNone(row)
            scope, conversation_id, subject, content, metadata_json = row
            self.assertEqual((scope, conversation_id), ("project", "conversation-1"))
            self.assertEqual(subject, "test_passed")
            self.assertEqual(content, "begin and observe returned structured results")
            self.assertEqual(
                json.loads(metadata_json),
                {
                    "environment": "test-environment",
                    "error_class": "none",
                    "expected": "MCP lifecycle completes",
                    "model": "test-model",
                    "plan_id": "plan-1",
                    "step_id": "step-1",
                    "tool": "unittest",
                    "uri": "test://mcp-lifecycle",
                },
            )
        self.assertFalse(result.isError)
        self.assertIn("cordis.runtime.v1", result.content[0].text)
        self.assertFalse(finished.isError)
        self.assertIn("cordis.feedback-result.v1", finished.content[0].text)
