"""Offline checks for the worker's protocol and AgentTools result handling."""

import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace as Item
from unittest.mock import AsyncMock

from wolfherd._probe import EVALUATOR, exact_result, exercise, rejects_unauthorized


def result(value, session=None, notice="", error=False):
    parts = [Item(text=value)]
    if session:
        parts.append(
            Item(
                text=(
                    f'\n\n<system-reminder>{notice}Pass session="{session}" in future '
                    "calls to this tool to continue this session.</system-reminder>"
                )
            )
        )
    return Item(isError=error, content=parts)


def client(*answers, props=("code", "session")):
    tool = Item(
        name=EVALUATOR, inputSchema={"properties": {prop: {} for prop in props}}
    )
    return Item(
        list_tools=AsyncMock(return_value=Item(tools=[tool])),
        call_tool=AsyncMock(side_effect=answers),
    )


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_schema_and_inventory(self):
        good = client()
        self.assertEqual(await exercise(good, "ready", ""), 0)
        good.call_tool.assert_not_called()
        for props in (("code",), ("session",), ()):
            self.assertEqual(await exercise(client(props=props), "ready", ""), 5)
        for tools in ([], [Item(name="other")], [Item(name=EVALUATOR)] * 2):
            good.list_tools.return_value = Item(tools=tools)
            self.assertEqual(await exercise(good, "ready", ""), 4)

    async def test_smoke_requires_exact_success(self):
        for text in (
            "17919",
            "7919.0",
            "Error: 7919",
            "Out[2]= 79190",
            "7919\nwarning",
        ):
            self.assertEqual(await exercise(client(result(text)), "smoke", ""), 6)
        self.assertFalse(exact_result(result("7919", error=True), "7919"))
        self.assertTrue(exact_result(result("Out[1]= 7919", "Test0001"), "7919"))
        unexpected = result("7919")
        unexpected.content.append(Item(text="more"))
        self.assertFalse(exact_result(unexpected, "7919"))

    async def test_reset_requires_verified_resume(self):
        sid = "Test0001"
        for reply in (
            result("False", sid),
            result("True"),
            result("True", "SomeoneElse"),
            result("True", sid, "unexpected notice"),
            result(
                "True",
                sid,
                "No saved state was found for the requested session ID, so a new empty session was started. ",
            ),
        ):
            session = client(reply)
            self.assertEqual(await exercise(session, "reset", sid), 7)
            session.call_tool.assert_awaited_once()
            self.assertNotIn("Remove", session.call_tool.await_args.args[1]["code"])

    async def test_reset_rechecks_scope_and_result(self):
        sid = "Test0001"
        for value, status in (("True", 0), ("False", 12)):
            s = client(result("Out[2]= True", sid), result(value, sid))
            self.assertEqual(await exercise(s, "reset", sid), status)
            args = s.call_tool.await_args.args[1]
            self.assertEqual(args["session"], sid)
            self.assertIn('Remove["Sessions`Test0001`*"]', args["code"])
            self.assertIn("System`$Context", args["code"])
            self.assertNotIn("Global", args["code"])

    async def test_http_response_is_not_readiness(self):
        for status in (200, 302, 403, 404, 406, 500):

            @asynccontextmanager
            async def stream(*args, status=status, **kwargs):
                yield Item(status_code=status)

            self.assertFalse(
                await rejects_unauthorized(Item(stream=stream), "http://127.0.0.1/mcp")
            )

    async def test_wrong_authorization_must_also_fail(self):
        @asynccontextmanager
        async def stream(*args, **kwargs):
            yield Item(status_code=200 if "headers" in kwargs else 401)

        self.assertFalse(
            await rejects_unauthorized(Item(stream=stream), "http://127.0.0.1/mcp")
        )
