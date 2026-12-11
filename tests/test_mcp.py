import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from agentblackbox import Divergence, PolicyViolation, RecordedFailure
from agentblackbox.asyncio import AsyncBlackBox
from agentblackbox.mcp import call_tool
from agentblackbox.scenario import from_recording, run_suite_async


class MCPTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "incident.jsonl"

    async def test_transport_error_and_policy(self):
        session = AsyncMock()
        session.call_tool.side_effect = OSError("private transport detail")
        async with AsyncBlackBox(self.path, "record") as box:
            with self.assertRaisesRegex(RecordedFailure, "OSError"):
                await call_tool(box, "catalog", "lookup", {}, session=session)
        self.assertNotIn("private transport detail", self.path.read_text())
        with self.assertRaises(PolicyViolation):
            async with AsyncBlackBox(self.path, "replay", policy=lambda n, a: False) as box:
                await call_tool(box, "catalog", "lookup", {}, session=session)
        session.call_tool.assert_awaited_once()

    async def test_server_identity_and_offline_result(self):
        result = {"content": [], "isError": True}
        session = AsyncMock()
        session.call_tool.return_value = Mock(model_dump=Mock(return_value=result))
        async with AsyncBlackBox(self.path, "record") as box:
            self.assertEqual(await call_tool(box, "inventory", "get", {}, session=session), result)
        async with AsyncBlackBox(self.path, "replay") as box:
            self.assertEqual(await call_tool(box, "inventory", "get", {}), result)
        with self.assertRaises(Divergence):
            async with AsyncBlackBox(self.path, "replay") as box:
                await call_tool(box, "billing", "get", {}, session=session)
        session.call_tool.assert_awaited_once()

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "requires optional MCP SDK")
    async def test_sdk_incident_to_offline_regression(self):
        from mcp.server.fastmcp import FastMCP
        from mcp.shared.memory import create_connected_server_and_client_session

        server = FastMCP("Inventory")
        hits = []

        @server.tool()
        def lookup(sku: str) -> str:
            hits.append(sku)
            return "available"

        async def agent(box, session=None):
            result = await call_tool(box, "inventory", "lookup", {"sku": "demo"}, session=session)
            return "manual_review" if result["isError"] else result["content"][0]["text"]

        key = bytes(range(32))
        async with create_connected_server_and_client_session(server) as session:
            async with AsyncBlackBox(self.path, "record", integrity_key=key) as box:
                self.assertEqual(await agent(box, session), "available")
                invalid = await call_tool(box, "inventory", "lookup", {}, session=session)
                self.assertTrue(invalid["isError"])
        async with AsyncBlackBox(self.path, "replay", integrity_key=key) as box:
            self.assertEqual(await agent(box), "available")
            self.assertEqual(await call_tool(box, "inventory", "lookup", {}), invalid)
        suite = from_recording(self.path, name="unavailable", expected_output="manual_review",
                               integrity_key=key)
        calls = suite["scenarios"][0]["calls"]
        calls.pop()
        calls[0]["output"] = invalid
        self.assertTrue((await run_suite_async(suite, agent))["passed"])
        self.assertEqual(hits, ["demo"])
