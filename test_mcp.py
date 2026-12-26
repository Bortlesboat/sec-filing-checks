"""Check the optional stdio server with an actual MCP client."""

import importlib.util
import sys
import unittest

from sec_filing_checks import questions, select


@unittest.skipUnless(importlib.util.find_spec("mcp"), "Install the mcp extra to test stdio")
class StdioServer(unittest.IsolatedAsyncioTestCase):
    async def test_tools_serve_prompts_only(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=sys.executable, args=["-B", "-m", "sec_filing_checks", "mcp"]
        )
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            tools = await client.list_tools()
            self.assertEqual({tool.name for tool in tools.tools}, {"list_cases", "get_question"})
            listed = await client.call_tool("list_cases", {"ticker": "MSTR"})
            self.assertFalse(listed.isError)
            rows = listed.structuredContent["result"]
            self.assertEqual(len(rows), 5)
            self.assertEqual(set(rows[0]), {"id", "ticker", "form", "category"})
            prompt = await client.call_tool("get_question", {"case_id": "purr"})
            self.assertEqual(prompt.structuredContent, questions(select(case_id="purr")))
            missing = await client.call_tool("get_question", {"case_id": "unknown"})
            self.assertTrue(missing.isError)
